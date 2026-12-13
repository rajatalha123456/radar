"""Outreach safety, proved on the real sending path (review fix 3; PL-04, PL-06, C6).

The Product Lane tests check the rules with the SMTP function replaced. These tests go further:
1. With OUTREACH_SENDING_ENABLED=false the real SMTP code is never reached: smtplib and raw
   sockets are booby-trapped, the mailbox has a host and a password, and every step of several
   sequences runs. The same trap fires as soon as sending is switched on, so it does catch.
2. With sending switched on, nothing goes out from a sequence that is not approved (draft,
   paused, or edited after approval).
3. With sending switched on, the daily limit, the sending window, the unsubscribe link,
   do-not-contact and the suppression list (address and domain) all still stop the e-mail.
"""

from __future__ import annotations

import smtplib
import socket
from datetime import datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.accounts import Contact
from app.models.outreach import Enrollment, OutreachMessage
from app.services import outreach_sender, outreach_service
from app.services.business_days import PKT
from tests import test_product_lane
from tests.test_product_lane import MONDAY_11, STEPS, make_due, make_lead, make_sequence

world = test_product_lane.world  # the Product Lane fixture (mailbox, product, lead, users)


class SmtpTrap:
    """Counts every attempt to open an SMTP connection or a socket, and refuses it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.attempts: list[str] = []
        monkeypatch.setattr(outreach_sender, "smtp_send", outreach_sender._smtp_send_default)
        monkeypatch.setenv("MAILBOX_SALES_PASSWORD", "not-a-real-password")
        for name in ("SMTP", "SMTP_SSL"):
            monkeypatch.setattr(smtplib, name, self._refuse(f"smtplib.{name}"))
        monkeypatch.setattr(socket, "create_connection", self._refuse("socket.create_connection"))

    def _refuse(self, what: str) -> Any:
        def refuse(*args: Any, **kwargs: Any) -> Any:
            self.attempts.append(what)
            raise OSError(f"{what} blocked by the test")

        return refuse


def enable_sending(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "outreach_sending_enabled", True)


def statuses(db) -> list[str]:
    return list(db.scalars(select(OutreachMessage.status).order_by(OutreachMessage.created_at)))


# ------------------------------------------------------------------ 1. the switch
def test_sending_disabled_never_reaches_smtp(db, world, monkeypatch) -> None:
    trap = SmtpTrap(monkeypatch)
    assert get_settings().outreach_sending_enabled is False  # the default (.env.example)
    first = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    second = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    leads = [world["lead"]] + [
        make_lead(db, world["product"], f"Company {i}", f"p{i}@c{i}.example") for i in range(3)
    ]
    outreach_service.enroll(
        db,
        first,
        world["marketing"],
        mailbox_id=world["box"].id,
        lead_ids=[x.id for x in leads[:2]],
    )
    outreach_service.enroll(
        db,
        second,
        world["marketing"],
        mailbox_id=world["box"].id,
        lead_ids=[x.id for x in leads[2:]],
    )
    for _ in STEPS:  # every step of every enrolment
        make_due(db)
        outreach_sender.run_due(db, now=MONDAY_11)
    assert trap.attempts == []
    assert statuses(db) == ["simulated"] * (len(STEPS) * len(leads))
    assert {e.status for e in db.scalars(select(Enrollment))} == {"completed"}


def test_the_trap_catches_a_real_send(db, world, monkeypatch) -> None:
    """Control: with sending on, the same setup does reach smtplib (and fails safely)."""
    trap = SmtpTrap(monkeypatch)
    enable_sending(monkeypatch)
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["failed"] == 1
    assert trap.attempts == ["smtplib.SMTP"]
    assert statuses(db) == ["failed"]


# ------------------------------------------------------------------ 2. approval (C6)
@pytest.mark.parametrize("state", ["draft", "paused", "edited_after_approval"])
def test_unapproved_sequences_send_nothing(db, world, fake_smtp, monkeypatch, state) -> None:
    enable_sending(monkeypatch)
    approve_by = None if state == "draft" else world["director"]
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=approve_by)
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    if state == "paused":
        outreach_service.pause(db, seq, world["director"])
    if state == "edited_after_approval":
        outreach_service.update_sequence(
            db, seq, {"steps": [{**STEPS[0], "body_template": "Changed text"}]}, world["marketing"]
        )
    assert seq.status != "approved"
    for days in range(0, 10):  # well past every step's due date
        make_due(db)
        outreach_sender.run_due(db, now=MONDAY_11 + timedelta(days=days))
    assert fake_smtp == []
    assert db.scalar(select(func.count()).select_from(OutreachMessage)) == 0
    # Approval is what lets it go.
    outreach_service.approve(db, seq, world["director"])
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["sent"] == 1 and len(fake_smtp) == 1


# ------------------------------------------------------------------ 3. limits and opt-outs
def test_daily_limit_holds_with_real_sending(db, world, fake_smtp, monkeypatch) -> None:
    enable_sending(monkeypatch)
    world["box"].daily_limit = 2
    db.commit()
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    leads = [world["lead"]] + [
        make_lead(db, world["product"], f"Company {i}", f"p{i}@c{i}.example") for i in range(4)
    ]
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[x.id for x in leads]
    )
    for minutes in (0, 30, 90, 300):  # several runs on the same day
        make_due(db)
        outreach_sender.run_due(db, now=MONDAY_11 + timedelta(minutes=minutes))
    assert len(fake_smtp) == 2


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2027, 1, 4, 9, 59, tzinfo=PKT),  # Monday before 10:00
        datetime(2027, 1, 4, 17, 30, tzinfo=PKT),  # after 17:00
        datetime(2027, 1, 9, 11, 0, tzinfo=PKT),  # Saturday
        datetime(2027, 1, 10, 11, 0, tzinfo=PKT),  # Sunday
    ],
)
def test_window_holds_with_real_sending(db, world, fake_smtp, monkeypatch, moment) -> None:
    enable_sending(monkeypatch)
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    for enr in db.scalars(select(Enrollment)):
        enr.next_send_at = moment - timedelta(days=1)
    db.commit()
    assert outreach_sender.run_due(db, now=moment)["processed"] == 0
    assert fake_smtp == []


def test_opt_outs_hold_with_real_sending(db, world, fake_smtp, monkeypatch, client) -> None:
    enable_sending(monkeypatch)
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    unsub = world["lead"]  # ali@gamma.example
    by_email = make_lead(db, world["product"], "Email Co", "x@email.example")
    by_domain = make_lead(db, world["product"], "Domain Co", "y@domain.example")
    dnc = make_lead(db, world["product"], "DNC Co", "z@dnc.example")
    ok = make_lead(db, world["product"], "Fine Co", "fine@fine.example")
    outreach_service.enroll(
        db,
        seq,
        world["marketing"],
        mailbox_id=world["box"].id,
        lead_ids=[x.id for x in (unsub, by_email, by_domain, dnc, ok)],
    )
    # After enrolment: an unsubscribe click, two suppressions and a do-not-contact mark.
    token = db.scalar(
        select(Enrollment.unsubscribe_token).where(Enrollment.contact_id == unsub.contact_id)
    )
    assert client.post(f"/api/v1/inbound/unsubscribe/{token}").status_code == 200
    outreach_service.suppress(db, email="X@Email.example", reason="manual")
    outreach_service.suppress(db, domain="domain.example", reason="do_not_contact")
    db.get(Contact, dnc.contact_id).do_not_contact = True
    db.commit()
    for _ in STEPS:
        make_due(db)
        outreach_sender.run_due(db, now=MONDAY_11)
    assert {str(msg["To"]) for _, msg in fake_smtp} == {"fine@fine.example"}
    assert len(fake_smtp) == len(STEPS)
    stopped = {
        e.contact_id: e.status for e in db.scalars(select(Enrollment)) if e.status != "completed"
    }
    assert stopped == {
        unsub.contact_id: "unsubscribed",
        by_email.contact_id: "stopped",
        by_domain.contact_id: "stopped",
        dnc.contact_id: "stopped",
    }
    # The unsubscribed address cannot be enrolled again in any sequence.
    other = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    again = outreach_service.enroll(
        db, other, world["marketing"], mailbox_id=world["box"].id, lead_ids=[unsub.id]
    )
    assert again["enrolled"] == 0
