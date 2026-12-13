"""Product Lane (PL-01..PL-07): catalogue and ICP, lead lists (CSV, directory, signals), website
enrichment, sequences with Director/Admin approval, the sender's safety rules (simulated mode,
per-mailbox limit, window, working days, suppression, unsubscribe link), replies and bounces
over a fake IMAP server, reply classification and demo tracking.

No test sends real e-mail: `fake_smtp` (conftest, autouse) records what would have been sent.
"""

import json
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.core.config import get_settings
from app.models.accounts import Account, Contact, Opportunity, ProductLead
from app.models.assist import Holiday
from app.models.core import Notification, Source, User
from app.models.kb import KBItem
from app.models.mail import Mailbox
from app.models.outreach import Enrollment, OutreachMessage, Sequence, Suppression
from app.services import (
    account_service,
    brief_service,
    mailbox_service,
    outreach_replies,
    outreach_sender,
    outreach_service,
    product_service,
    settings_service,
)
from app.services.business_days import PKT

# Monday 4 January 2027, 11:00 Pakistan time: inside the default window.
MONDAY_11 = datetime(2027, 1, 4, 11, 0, tzinfo=PKT)


# ------------------------------------------------------------------ helpers
def answer(fake_providers, *responses: str) -> None:
    for provider in fake_providers.values():
        provider.responses = list(responses)


def make_product(db, title: str = "Novu HRMS") -> KBItem:
    item = KBItem(type="product", title=title, body="Payroll and HR for mid-sized companies.")
    db.add(item)
    db.commit()
    return item


def make_lead(
    db, product: KBItem, name: str = "Gamma Textiles", email: str | None = "ali@gamma.example"
) -> ProductLead:
    account = account_service.find_or_create(db, name, type_slug="other", city="Lahore")
    contact = None
    if email:
        contact = Contact(
            account_id=account.id, name="Mr. Ali Raza", email=email, data_source="test"
        )
        db.add(contact)
        db.flush()
    lead, _ = product_service.add_lead(db, product, account, contact=contact)
    return lead


def make_mailbox(db, email: str = "sales@novulabs.net", limit: int = 40) -> Mailbox:
    box = Mailbox(
        email=email,
        username=email,
        secret_ref="MAILBOX_SALES_PASSWORD",
        smtp_host="smtp.test",
        smtp_port=587,
        imap_host="imap.test",
        daily_limit=limit,
        use_for_outreach=True,
        log_emails=False,
    )
    db.add(box)
    db.commit()
    return box


STEPS = [
    {
        "subject_template": "HR for {{company}}",
        "body_template": "Dear {{first_name}},\n\n{{first_line}}\n\n{{product}} helps.\n\n"
        "{{sender_name}}",
    },
    {
        "delay_days": 3,
        "subject_template": "Following up",
        "body_template": "Hi {{first_name}}, a short follow-up on {{product}}.",
    },
]


def make_sequence(db, owner: User, product: KBItem, approve_by: User | None = None) -> Sequence:
    seq = outreach_service.create_sequence(
        db,
        {"name": "HRMS intro", "product_kb_id": product.id, "steps": STEPS, "personalize": False},
        owner,
    )
    if approve_by is not None:
        outreach_service.approve(db, seq, approve_by)
    return seq


def make_due(db) -> None:
    for enr in db.scalars(select(Enrollment).where(Enrollment.status == "active")):
        enr.next_send_at = MONDAY_11 - timedelta(minutes=1)
    db.commit()


def no_gaps(db, **extra: Any) -> None:
    cfg = settings_service.get(db, "outreach")
    settings_service.update(
        db,
        {"outreach": {**cfg, "min_gap_minutes": 0, "max_jitter_minutes": 0, **extra}},
    )


@pytest.fixture
def world(db, make_user):  # type: ignore[no-untyped-def]
    marketing = make_user("marketing", name="Sara Marketing")
    director = make_user("director", name="Dina Director")
    product = make_product(db)
    lead = make_lead(db, product)
    box = make_mailbox(db)
    no_gaps(db)
    return {
        "marketing": marketing,
        "director": director,
        "product": product,
        "lead": lead,
        "box": box,
    }


# ------------------------------------------------------------------ approval gate (C6)
def test_sequence_cannot_send_until_director_or_admin_approves(db, world, as_role) -> None:
    client, marketing = as_role("marketing")
    resp = client.post(
        "/api/v1/sequences",
        json={"name": "Intro", "product_kb_id": str(world["product"].id), "steps": STEPS},
    )
    assert resp.status_code == 201, resp.text
    seq_id = resp.json()["id"]
    assert resp.json()["status"] == "draft"
    enrolled = client.post(
        f"/api/v1/sequences/{seq_id}/enroll",
        json={"mailbox_id": str(world["box"].id), "lead_ids": [str(world["lead"].id)]},
    )
    assert enrolled.json() == {"enrolled": 1, "skipped": []}
    # Marketing writes but cannot approve.
    assert client.post(f"/api/v1/sequences/{seq_id}/approve").status_code == 403
    assert client.post(f"/api/v1/sequences/{seq_id}/submit").status_code == 200
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["processed"] == 0
    assert db.scalar(select(func.count()).select_from(OutreachMessage)) == 0
    review = db.scalar(
        select(Notification).where(
            Notification.user_id == world["director"].id, Notification.type == "sequence_review"
        )
    )
    assert review is not None
    # The Director approves (A); a Director cannot edit (no W).
    director_client, _ = as_role("director")
    assert (
        director_client.patch(f"/api/v1/sequences/{seq_id}", json={"name": "X"}).status_code == 403
    )
    approved = director_client.post(f"/api/v1/sequences/{seq_id}/approve")
    assert approved.json()["status"] == "approved"
    assert outreach_sender.run_due(db, now=MONDAY_11)["simulated"] == 1


def test_editing_an_approved_sequence_needs_new_approval(db, world) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    assert seq.status == "approved"
    outreach_service.update_sequence(
        db, seq, {"steps": [{**STEPS[0], "subject_template": "New subject"}]}, world["marketing"]
    )
    assert seq.status == "draft" and seq.approved_by is None
    # Notes alone do not change what is sent.
    outreach_service.approve(db, seq, world["director"])
    outreach_service.update_sequence(db, seq, {"notes": "for Q1"}, world["marketing"])
    assert seq.status == "approved"
    # Paused sequences send nothing.
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    outreach_service.pause(db, seq, world["director"])
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["processed"] == 0


def test_templates_only_allow_known_variables(db, world) -> None:
    with pytest.raises(Exception, match="unknown variables: password"):
        outreach_service.create_sequence(
            db,
            {"name": "Bad", "steps": [{"subject_template": "Hi", "body_template": "{{password}}"}]},
            world["marketing"],
        )


# ------------------------------------------------------------------ sending rules (PL-04)
def test_simulated_mode_sends_nothing_and_adds_unsubscribe_link(
    db, world, fake_smtp, monkeypatch
) -> None:
    assert get_settings().outreach_sending_enabled is False
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    make_due(db)
    result = outreach_sender.run_due(db, now=MONDAY_11)
    assert result["simulated"] == 1 and result["sent"] == 0
    assert fake_smtp == []
    msg = db.scalar(select(OutreachMessage))
    enr = db.scalar(select(Enrollment))
    assert msg.status == "simulated"
    assert msg.subject == "HR for Gamma Textiles"
    assert msg.body.startswith("Dear Ali,")  # titles are skipped in the first name
    assert "Novu HRMS helps." in msg.body
    assert f"/api/v1/inbound/unsubscribe/{enr.unsubscribe_token}" in msg.body
    assert "\n\n\n" not in msg.body  # the empty {{first_line}} leaves no gap
    # Next step: three days later, inside the window.
    assert enr.current_step == 1 and enr.status == "active"
    assert enr.next_send_at.astimezone(PKT).date() == date(2027, 1, 7)
    lead = db.get(ProductLead, world["lead"].id)
    assert lead.status == "contacted"


def test_real_sending_uses_smtp_with_list_unsubscribe(db, world, fake_smtp, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "outreach_sending_enabled", True)
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["sent"] == 1
    ((sender, msg),) = fake_smtp
    assert sender == "sales@novulabs.net"
    assert msg["To"] == "ali@gamma.example"
    assert msg["List-Unsubscribe"].startswith("<http")
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "Unsubscribe:" in msg.get_content()
    first_id = msg["Message-ID"]
    # The follow-up is threaded under the first message.
    make_due(db)
    outreach_sender.run_due(db, now=MONDAY_11)
    assert fake_smtp[1][1]["In-Reply-To"] == first_id
    assert db.scalar(select(Enrollment)).status == "completed"


def test_smtp_failure_retries_then_stops(db, world, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "outreach_sending_enabled", True)

    def broken(box: Mailbox, msg: EmailMessage) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(outreach_sender, "smtp_send", broken)
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    for _ in range(3):
        make_due(db)
        outreach_sender.run_due(db, now=MONDAY_11)
    enr = db.scalar(select(Enrollment))
    assert enr.status == "stopped" and "failed 3 times" in enr.stop_reason
    assert db.scalar(select(func.count()).select_from(OutreachMessage)) == 3


def test_per_mailbox_daily_limit(db, world) -> None:
    world["box"].daily_limit = 2
    db.commit()
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    leads = [world["lead"]] + [
        make_lead(db, world["product"], f"Company {i}", f"p{i}@c{i}.example") for i in range(3)
    ]
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[x.id for x in leads]
    )
    make_due(db)
    result = outreach_sender.run_due(db, now=MONDAY_11)
    assert result["simulated"] == 2 and result["waiting"] == 2
    waiting = db.scalars(select(Enrollment).where(Enrollment.current_step == 0)).all()
    # Postponed to the next opening: Tuesday 10:00 PKT.
    assert {w.next_send_at.astimezone(PKT) for w in waiting} == {
        datetime(2027, 1, 5, 10, 0, tzinfo=PKT)
    }
    # Later the same day nothing more goes out from this mailbox.
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11 + timedelta(hours=2))["simulated"] == 0


def test_minimum_gap_between_sends_from_one_mailbox(db, world) -> None:
    no_gaps(db, min_gap_minutes=5)
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    other = make_lead(db, world["product"], "Delta Mills", "zara@delta.example")
    outreach_service.enroll(
        db,
        seq,
        world["marketing"],
        mailbox_id=world["box"].id,
        lead_ids=[world["lead"].id, other.id],
    )
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["simulated"] == 1
    assert outreach_sender.run_due(db, now=MONDAY_11 + timedelta(minutes=2))["simulated"] == 0
    assert outreach_sender.run_due(db, now=MONDAY_11 + timedelta(minutes=6))["simulated"] == 1


@pytest.mark.parametrize(
    "moment",
    [
        datetime(2027, 1, 4, 9, 59, tzinfo=PKT),  # before 10:00
        datetime(2027, 1, 4, 17, 0, tzinfo=PKT),  # 17:00 is closed
        datetime(2027, 1, 9, 11, 0, tzinfo=PKT),  # Saturday
        datetime(2027, 1, 5, 11, 0, tzinfo=PKT),  # a holiday (added below)
    ],
)
def test_nothing_is_sent_outside_the_window(db, world, moment) -> None:
    db.add(Holiday(date=date(2027, 1, 5), name="Test holiday"))
    db.commit()
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    for enr in db.scalars(select(Enrollment)):
        enr.next_send_at = moment - timedelta(days=3)
    db.commit()
    assert outreach_sender.run_due(db, now=moment)["processed"] == 0


def test_window_next_open() -> None:
    w = outreach_service.Window(
        start=datetime(2027, 1, 1, 10).time(),
        end=datetime(2027, 1, 1, 17).time(),
        days={0, 1, 2, 3, 4},
        holidays={date(2027, 1, 5)},
    )
    friday_evening = datetime(2027, 1, 8, 18, 0, tzinfo=PKT)
    assert w.next_open(friday_evening) == datetime(2027, 1, 11, 10, 0, tzinfo=PKT)
    monday_night = datetime(2027, 1, 4, 20, 0, tzinfo=PKT)
    assert w.next_open(monday_night) == datetime(2027, 1, 6, 10, 0, tzinfo=PKT)  # skips holiday
    assert w.next_open(MONDAY_11) == MONDAY_11


# ------------------------------------------------------------------ suppression (PL-06)
def test_enrolment_skips_suppressed_bounced_and_do_not_contact(db, world) -> None:
    seq = make_sequence(db, world["marketing"], world["product"])
    by_email = make_lead(db, world["product"], "Suppressed Co", "x@supp.example")
    by_domain = make_lead(db, world["product"], "Domain Co", "y@blocked.example")
    dnc = make_lead(db, world["product"], "DNC Co", "z@dnc.example")
    bounced = make_lead(db, world["product"], "Bounce Co", "b@bounce.example")
    no_email = make_lead(db, world["product"], "No Email Co", None)
    outreach_service.suppress(db, email="X@Supp.example", reason="manual")
    outreach_service.suppress(db, domain="@blocked.example", reason="do_not_contact")
    db.get(Contact, dnc.contact_id).do_not_contact = True
    db.get(Contact, bounced.contact_id).email_bounced_at = MONDAY_11
    db.commit()
    result = outreach_service.enroll(
        db,
        seq,
        world["marketing"],
        mailbox_id=world["box"].id,
        lead_ids=[world["lead"].id, by_email.id, by_domain.id, dnc.id, bounced.id, no_email.id],
    )
    assert result["enrolled"] == 1
    reasons = {s["name"]: s["reason"] for s in result["skipped"]}
    assert reasons == {
        "Suppressed Co": "on the suppression list (manual)",
        "Domain Co": "on the suppression list (do_not_contact)",
        "DNC Co": "marked do-not-contact",
        "Bounce Co": "address bounced",
        "No Email Co": "no e-mail address",
    }
    # Enrolling the same lead again is refused while it is active.
    again = outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    assert again["skipped"] == [
        {"name": "Gamma Textiles", "reason": "already in an active sequence"}
    ]


def test_suppression_added_later_stops_the_sequence(db, world) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    outreach_service.suppress(db, domain="gamma.example", reason="manual")
    enr = db.scalar(select(Enrollment))
    assert enr.status == "stopped" and enr.stop_reason == "suppressed: manual"
    # Also checked at send time (e.g. a contact marked do-not-contact after enrolment).
    other = make_lead(db, world["product"], "Late Co", "late@late.example")
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[other.id]
    )
    db.get(Contact, other.contact_id).do_not_contact = True
    db.commit()
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["stopped"] == 1
    assert db.scalar(select(func.count()).select_from(OutreachMessage)) == 0


def test_suppression_api_and_manual_removal_only(db, world, as_role) -> None:
    client, _ = as_role("bd_executive")
    resp = client.post("/api/v1/suppression", json={"email": "Who@Else.example"})
    assert resp.status_code == 201 and resp.json()["email"] == "who@else.example"
    assert (
        client.post(
            "/api/v1/suppression", json={"email": "a@b.example", "domain": "b.example"}
        ).status_code
        == 400
    )
    listed = client.get("/api/v1/suppression").json()
    assert listed["total"] == 1
    unsub = outreach_service.suppress(db, email="gone@x.example", reason="unsubscribe")
    assert client.delete(f"/api/v1/suppression/{unsub.id}").status_code == 409
    assert client.delete(f"/api/v1/suppression/{resp.json()['id']}").status_code == 204
    architect, _ = as_role("architect")
    assert architect.get("/api/v1/suppression").status_code == 403


# ------------------------------------------------------------------ unsubscribe link
def test_unsubscribe_link_confirms_then_suppresses(db, world, client) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    other_seq = make_sequence(
        db, world["marketing"], world["product"], approve_by=world["director"]
    )
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    enr = db.scalar(select(Enrollment))
    url = f"/api/v1/inbound/unsubscribe/{enr.unsubscribe_token}"
    page = client.get(url)  # no login needed; GET changes nothing (link scanners)
    assert page.status_code == 200 and '<form method="post"' in page.text
    db.refresh(enr)
    assert enr.status == "active"
    done = client.post(url)  # one click, no CSRF cookie (List-Unsubscribe-Post)
    assert done.status_code == 200 and "You are unsubscribed" in done.text
    db.expire_all()
    assert db.get(Enrollment, enr.id).status == "unsubscribed"
    assert (
        db.scalar(select(Suppression.reason).where(Suppression.email == "ali@gamma.example"))
        == "unsubscribe"
    )
    contact = db.get(Contact, world["lead"].contact_id)
    assert contact.do_not_contact is True
    # Cannot be enrolled in any other sequence.
    result = outreach_service.enroll(
        db, other_seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    assert result["enrolled"] == 0
    assert "You are unsubscribed" in client.get(url).text  # the link stays answered
    assert client.get("/api/v1/inbound/unsubscribe/not-a-real-token-123456789").status_code == 404


# ------------------------------------------------------------------ replies and bounces (PL-05)
def email_bytes(
    sender: str, to: str, subject: str, msg_id: str, body: str = "Thanks", **headers: str
) -> bytes:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"], msg["Message-ID"] = sender, to, subject, msg_id
    for k, v in headers.items():
        msg[k.replace("_", "-")] = v
    msg.set_content(body)
    return msg.as_bytes()


class FakeImap:
    def __init__(self, messages: dict[int, bytes]) -> None:
        self.messages = messages

    def login(self, user: str, password: str) -> Any:
        return "OK", [b"Logged in"]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> Any:
        return "OK", [b"1"]

    def response(self, code: str) -> Any:
        return code, [b"7"]

    def uid(self, command: str, *args: Any) -> Any:
        if command == "search":
            criteria = args[-1]
            low = int(criteria.split()[1].split(":")[0]) if criteria.startswith("UID") else 1
            return "OK", [" ".join(str(u) for u in self.messages if u >= low).encode()]
        uid = int(args[0])
        return "OK", [(f"{uid} (BODY[] {{1}}".encode(), self.messages[uid]), b")"]

    def logout(self) -> Any:
        return "BYE", []


def classify_json(category: str) -> str:
    return json.dumps(
        {
            "category": category,
            "confidence": 0.9,
            "reason": "test",
            "suggested_reply": "Thank you, shall we book a demo on Tuesday?",
        }
    )


def test_interested_reply_over_imap_stops_sequence_and_opens_opportunity(
    db, world, fake_providers, monkeypatch
) -> None:
    owner = world["marketing"]
    seq = make_sequence(db, owner, world["product"], approve_by=world["director"])
    outreach_service.enroll(db, seq, owner, mailbox_id=world["box"].id, lead_ids=[world["lead"].id])
    make_due(db)
    outreach_sender.run_due(db, now=MONDAY_11)
    sent = db.scalar(select(OutreachMessage))
    fake = FakeImap({1: b"Subject: old\r\n\r\nold"})
    monkeypatch.setattr(mailbox_service, "connect", lambda host, port: fake)
    monkeypatch.setenv("MAILBOX_SALES_PASSWORD", "pw")
    mailbox_service.poll_mailbox(db, world["box"])  # first poll starts from now
    answer(fake_providers, classify_json("interested"))
    fake.messages[2] = email_bytes(
        "Ali Raza <ali@gamma.example>",
        "sales@novulabs.net",
        "Re: HR for Gamma Textiles",
        "<reply-1@gamma.example>",
        body="Sounds good, please call me next week.",
        In_Reply_To=sent.message_id,
    )
    mailbox_service.poll_all(db)
    db.expire_all()
    enr = db.scalar(select(Enrollment))
    assert enr.status == "replied"
    reply = db.scalar(select(OutreachMessage).where(OutreachMessage.direction == "in"))
    assert reply.reply_category == "interested" and reply.category_set_by == "ai"
    assert reply.suggested_reply.startswith("Thank you")
    opp = db.get(Opportunity, reply.opportunity_id)
    assert opp.source == "outreach" and opp.products == ["Novu HRMS"]
    assert opp.owner_id == owner.id
    alert = db.scalar(
        select(Notification).where(
            Notification.user_id == owner.id,
            Notification.type == "outreach_interested",
            Notification.channel == "in_app",
        )
    )
    # Marketing cannot open the Architect Assist workspace: the alert links to the account.
    assert alert is not None and alert.link == f"/accounts/{opp.account_id}"
    # Nothing more is sent to this contact.
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11 + timedelta(days=4))["processed"] == 0
    # Polling again does not store the reply twice.
    mailbox_service.poll_mailbox(db, world["box"])
    assert db.scalar(select(func.count()).where(OutreachMessage.direction == "in")) == 1


def test_any_reply_stops_all_sequences_of_the_contact(db, world, fake_providers) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    answer(fake_providers, classify_json("not_now"))
    raw = email_bytes(
        "ali@gamma.example", "sales@novulabs.net", "Re: hi", "<r2@g>", body="Not this quarter."
    )
    row = outreach_replies.handle_inbound(db, world["box"], raw)  # matched by sender address
    db.refresh(row)
    assert row is not None and row.reply_category == "not_now"
    assert db.scalar(select(Enrollment)).status == "replied"
    assert db.scalar(select(func.count()).select_from(Opportunity)) == 0


def test_unsubscribe_reply_and_manual_override(db, world, fake_providers, as_role) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    answer(fake_providers, classify_json("other"))
    client, _ = as_role("marketing")
    enr = db.scalar(select(Enrollment))
    resp = client.post(
        f"/api/v1/enrollments/{enr.id}/reply",
        json={"subject": "Re: HR", "body": "Please remove me from your list."},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["reply_category"] == "other"
    fixed = client.patch(
        f"/api/v1/messages/{resp.json()['id']}", json={"reply_category": "unsubscribe"}
    )
    assert fixed.json()["reply_category"] == "unsubscribe"
    assert fixed.json()["category_set_by"] == "user"
    assert outreach_service.suppression_reason(db, "ali@gamma.example") == "unsubscribe"
    listed = client.get("/api/v1/messages?direction=in&category=unsubscribe").json()
    assert listed["total"] == 1


def test_bounce_marks_contact_and_suppresses(db, world) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    make_due(db)
    outreach_sender.run_due(db, now=MONDAY_11)
    raw = email_bytes(
        "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
        "sales@novulabs.net",
        "Delivery Status Notification (Failure)",
        "<bounce-1@google>",
        body="Final-Recipient: rfc822; ali@gamma.example\nStatus: 5.1.1",
    )
    row = outreach_replies.handle_inbound(db, world["box"], raw)
    assert row is not None and row.is_bounce
    db.expire_all()
    assert db.scalar(select(Enrollment)).status == "bounced"
    assert db.get(Contact, world["lead"].contact_id).email_bounced_at is not None
    assert outreach_service.suppression_reason(db, "ali@gamma.example") == "bounce"


def test_confidential_reply_is_not_sent_to_ai(db, world, fake_providers) -> None:
    account = db.get(Account, world["lead"].account_id)
    account.confidential = True
    db.commit()
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    raw = email_bytes("ali@gamma.example", "sales@novulabs.net", "Re", "<c1@g>")
    row = outreach_replies.handle_inbound(db, world["box"], raw)
    assert row.ai_status == "needs_review"
    assert all(p.calls == [] for p in fake_providers.values())


# ------------------------------------------------------------------ AI personalisation
def test_ai_first_line_is_added_and_reused(db, world, fake_providers) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    seq.personalize = True
    db.commit()
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    answer(
        fake_providers,
        json.dumps({"first_line": "Congratulations on the new Lahore plant.", "confidence": 0.8}),
    )
    make_due(db)
    outreach_sender.run_due(db, now=MONDAY_11)
    msg = db.scalar(select(OutreachMessage))
    assert "Congratulations on the new Lahore plant." in msg.body
    assert db.scalar(select(Enrollment)).first_line.startswith("Congratulations")


def test_ai_failure_does_not_block_the_step(db, world, fake_providers) -> None:
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    seq.personalize = True
    db.commit()
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    answer(fake_providers, "not json", "still not json", "nope", "nope")
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["simulated"] == 1


# ------------------------------------------------------------------ leads (PL-01..03, PL-07)
def test_catalogue_icp_and_fit_score(db, world, as_role) -> None:
    client, _ = as_role("bd_executive")
    product = world["product"]
    resp = client.put(
        f"/api/v1/products/{product.id}/icp",
        json={"cities": ["Lahore"], "keywords": ["textile"], "account_types": ["bank"]},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["icp"]["cities"] == ["Lahore"]
    products = client.get("/api/v1/products").json()
    assert products[0]["lead_count"] == 1
    db.refresh(product)
    new = make_lead(db, product, "Lahore Textile Mills", "m@ltm.example")
    assert new.fit_score == 67  # city and keyword match, type does not


def test_csv_import_creates_accounts_contacts_and_leads(db, world, as_role) -> None:
    client, _ = as_role("marketing")
    csv = (
        "Company,Website,City,Contact,Email,Title\n"
        "Omega Foods,omega.example,Karachi,Hina Shah,hina@omega.example,HR Manager\n"
        "Gamma Textiles,,,,,\n"
        ",,,,,\n"
    )
    resp = client.post(
        f"/api/v1/product-leads/import?product_kb_id={world['product'].id}",
        files={"file": ("leads.csv", csv.encode(), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["created"] == 1 and resp.json()["updated"] == 1
    assert resp.json()["skipped"] == 1
    contact = db.scalar(select(Contact).where(Contact.email == "hina@omega.example"))
    assert contact.data_source == "csv import: leads.csv"
    lead = db.scalar(select(ProductLead).where(ProductLead.contact_id == contact.id))
    assert lead.source == "csv"
    listed = client.get(f"/api/v1/product-leads?product_kb_id={world['product'].id}").json()
    assert listed["total"] == 2


def test_directory_source_feeds_a_product_list(db, world) -> None:
    from app.services import reg_crawl_service

    source = Source(
        name="Chamber list",
        module="account_list",
        adapter_key="test_list",
        base_url="https://chamber.example/members",
        config={"product_kb_id": str(world["product"].id)},
    )
    db.add(source)
    db.commit()

    class Adapter:
        async def fetch_list(self, since: Any) -> list[dict[str, str]]:
            return [{"name": "Zeta Garments"}]

        async def fetch_detail(self, item: dict[str, str]) -> dict[str, str]:
            return item

        def parse(self, item: dict[str, str]) -> Any:
            return type("P", (), {"fields": item})()

    reg_crawl_service.import_account_list(db, source, adapter=Adapter())  # type: ignore[arg-type]
    lead = db.scalar(select(ProductLead).join(Account).where(Account.name == "Zeta Garments"))
    assert lead is not None and lead.source == "directory"


@respx.mock
def test_enrichment_reads_the_lead_website(db, world, as_role, monkeypatch) -> None:
    monkeypatch.setattr(brief_service, "public_url_error", lambda url: None)
    monkeypatch.setattr("app.services.lead_enrichment.public_url_error", lambda url: None)
    account = db.get(Account, world["lead"].account_id)
    account.website = "https://gamma.example"
    db.commit()
    respx.get("https://gamma.example/robots.txt").mock(return_value=httpx.Response(404))
    # Most specific route first: respx matches routes in order.
    respx.get("https://gamma.example/contact-us").mock(
        return_value=httpx.Response(
            200,
            headers={"content-type": "text/html"},
            html="<body><a href='mailto:hr@gamma.example'>HR</a> Call +92 42 3571 2345"
            " logo@2x.png</body>",
        )
    )
    respx.get("https://gamma.example").mock(
        return_value=httpx.Response(
            200,
            headers={"content-type": "text/html"},
            html="<html><head><title>Gamma Textiles</title>"
            "<meta name='description' content='Denim maker in Lahore'></head>"
            "<body><a href='/contact-us'>Contact</a><p>Textile exporter.</p></body></html>",
        )
    )
    client, _ = as_role("marketing")
    resp = client.post(f"/api/v1/product-leads/{world['lead'].id}/enrich")
    assert resp.status_code == 200, resp.text
    found = resp.json()["enrichment"]
    assert found["emails"] == ["hr@gamma.example"]
    assert found["phones"] == ["04235712345"]
    assert "Denim maker" in found["description"]
    # A found address can become a contact; others are refused.
    assert (
        client.post(
            f"/api/v1/product-leads/{world['lead'].id}/contacts",
            json={"email": "ceo@gamma.example"},
        ).status_code
        == 400
    )
    added = client.post(
        f"/api/v1/product-leads/{world['lead'].id}/contacts",
        json={"email": "hr@gamma.example", "name": "HR desk"},
    )
    assert added.status_code == 201, added.text
    assert added.json()["data_source"] == "Website https://gamma.example/contact-us"


def test_demo_tracking(db, world, as_role) -> None:
    client, _ = as_role("bd_executive")
    lead_id = world["lead"].id
    for status in ("booked", "held", "trial"):
        resp = client.post(f"/api/v1/product-leads/{lead_id}/demo", json={"status": status})
        assert resp.status_code == 200, resp.text
    back = client.post(f"/api/v1/product-leads/{lead_id}/demo", json={"status": "booked"})
    assert back.status_code == 400
    done = client.post(
        f"/api/v1/product-leads/{lead_id}/demo", json={"status": "converted", "note": "PO"}
    ).json()
    assert done["demo_status"] == "converted" and done["status"] == "won"
    assert [h["status"] for h in done["demo_history"]] == ["booked", "held", "trial", "converted"]
    assert client.get("/api/v1/product-leads?demo_status=converted").json()["total"] == 1


def test_product_lane_permissions(db, world, as_role) -> None:
    for role in ("architect", "bid_coordinator"):
        client, _ = as_role(role)
        assert client.get("/api/v1/sequences").status_code == 403
        assert client.get("/api/v1/product-leads").status_code == 403
    director, _ = as_role("director")
    assert director.get("/api/v1/sequences").status_code == 200
    assert (
        director.post("/api/v1/sequences", json={"name": "Nope", "steps": STEPS}).status_code == 403
    )


def test_preview_and_status(db, world, as_role) -> None:
    seq = make_sequence(db, world["marketing"], world["product"])
    client, _ = as_role("marketing")
    preview = client.get(
        f"/api/v1/sequences/{seq.id}/preview?contact_id={world['lead'].contact_id}"
    ).json()
    assert preview[0]["subject"] == "HR for Gamma Textiles"
    assert "Unsubscribe:" in preview[0]["body"]
    status = client.get("/api/v1/outreach/status").json()
    assert status["sending_enabled"] is False
    assert status["mailboxes"][0]["email"] == "sales@novulabs.net"


def test_outreach_send_job_runs(db, world, as_role) -> None:
    client, _ = as_role("admin")
    resp = client.post("/api/v1/jobs/run", json={"job_name": "outreach_send"})
    assert resp.status_code == 202, resp.text


def test_free_text_icp_in_kb_attributes_does_not_break_the_catalogue(db, as_role) -> None:
    db.add(
        KBItem(
            type="product",
            title="Legacy product",
            body="x",
            attributes={"icp": "Banks and microfinance banks"},
        )
    )
    db.add(
        KBItem(
            type="product",
            title="List ICP",
            body="x",
            attributes={"icp": {"cities": "Lahore, Karachi"}},
        )
    )
    db.commit()
    client, _ = as_role("marketing")
    resp = client.get("/api/v1/products")
    assert resp.status_code == 200, resp.text
    by_title = {p["title"]: p["icp"] for p in resp.json()}
    assert by_title["Legacy product"]["notes"] == "Banks and microfinance banks"
    assert by_title["List ICP"]["cities"] == ["Lahore", "Karachi"]
