"""Section 7 data privacy, proved end to end (review fix 2).

1. Confidential records never reach any AI provider: research briefs, call recordings
   (Whisper on Groq), call notes, proposal drafts, signal scoring, reply classification,
   outreach first lines and the next best action. The hard blocks hold even when an Admin
   lists "no-training" providers; only the next best action follows that setting (BRD Section 7).
2. Every AI call goes through LLMService, so nothing can skip these checks or the Redactor.
3. Briefs, call notes and proposals pass the Redactor: no e-mail address, phone number, CNIC,
   money amount or known person name reaches the provider.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.ai.llm_service import AIUnavailable
from app.ai.redactor import Redactor
from app.models.accounts import Account
from app.models.assist import Inquiry, Meeting
from app.services import (
    account_ai,
    brief_service,
    inquiry_service,
    meeting_service,
    outreach_replies,
    outreach_sender,
    outreach_service,
    proposal_service,
    settings_service,
    signal_service,
)
from tests import test_product_lane
from tests.conftest import FakeProvider
from tests.test_assist import (
    brief_json,
    make_opp,
    notes_json,
    proposal_json,
    public_dns,  # noqa: F401 - autouse fixture: no real DNS lookups
    rate_cards,
    wav_bytes,
)
from tests.test_product_lane import MONDAY_11, email_bytes, make_due, make_sequence

world = test_product_lane.world  # the Product Lane fixture (mailbox, product, lead, users)

APP = Path(__file__).resolve().parent.parent / "app"

# Personal data planted in the inputs; none of it may appear in what a provider receives.
EMAIL = "sara.khan@meezan.example.pk"
PHONE = "0300-1234567"
CNIC = "35202-1234567-1"
AMOUNT = "PKR 4.5 million"
CONTACT = "Sara Khan"


def every_call(providers: dict[str, FakeProvider]) -> list[Any]:
    return [
        c
        for p in providers.values()
        for c in (*p.calls, *p.transcribe_calls, *[{"embed": t} for t in p.embed_calls])
    ]


def sent_text(providers: dict[str, FakeProvider]) -> str:
    return json.dumps([c for p in providers.values() for c in p.calls], default=str)


def plenty(providers: dict[str, FakeProvider]) -> None:
    """Give the providers answers, so that a call that should not happen would succeed (and
    be recorded) instead of failing for lack of a scripted response."""
    for p in providers.values():
        p.responses = [brief_json(), notes_json(), proposal_json()] * 5


def allow_no_training_providers(db) -> None:
    """The Admin opt-in of BRD Section 7: providers said not to train on data."""
    settings_service.update(db, {"ai": {"no_training_providers": ["gemini", "groq"]}})


# ------------------------------------------------------------------ 1. confidential records
@pytest.mark.parametrize("admin_opt_in", [False, True], ids=["default", "no_training_listed"])
def test_confidential_records_never_reach_any_ai_provider(
    db,
    make_user,
    fake_providers,
    monkeypatch,
    world,
    admin_opt_in,
) -> None:
    if admin_opt_in:
        allow_no_training_providers(db)
    plenty(fake_providers)
    architect = make_user("architect")
    # Inquiries are created first and flagged after, so no brief may be made on creation.
    monkeypatch.setattr(inquiry_service, "enqueue_brief", lambda _id: None)

    # Research brief: the inquiry's account is confidential ...
    opp = make_opp(db, architect, confidential=True, name="Secret Bank Ltd")
    inquiry, _ = inquiry_service.create_inquiry(
        db, {"name": "X", "email": "x@gmail.com", "message": "We need goAML"}, channel="phone"
    )
    inquiry.account_id, inquiry.brief_status = opp.account_id, "pending"
    db.commit()
    assert brief_service.process_brief(db, inquiry.id) == "needs_review"
    # ... or only its opportunity is (the account is not).
    open_opp = make_opp(db, architect, name="Open Account Ltd")
    open_opp.confidential = True
    inquiry2, _ = inquiry_service.create_inquiry(
        db, {"name": "Y", "email": "y@gmail.com", "message": "Pricing please"}, channel="phone"
    )
    inquiry2.opportunity_id, inquiry2.account_id = open_opp.id, open_opp.account_id
    db.commit()
    assert brief_service.process_brief(db, inquiry2.id) == "needs_review"

    # Call recording: refused on upload, and refused again by the transcription job when the
    # account became confidential after the upload (audio cannot be redacted).
    monkeypatch.setattr(meeting_service, "ffmpeg_path", lambda: None)
    meeting = meeting_service.create_meeting(db, opp, {}, architect)
    with pytest.raises(Exception, match="confidential"):
        meeting_service.attach_recording(db, meeting, wav_bytes(), "call.wav")
    later = make_opp(db, architect, name="Later Secret Ltd")
    late_meeting = meeting_service.create_meeting(db, later, {}, architect)
    monkeypatch.setattr(meeting_service, "enqueue_transcribe", lambda _id: None)
    meeting_service.attach_recording(db, late_meeting, wav_bytes(), "call.wav")
    db.get(Account, later.account_id).confidential = True
    db.commit()
    assert meeting_service.transcribe(db, late_meeting.id) == "needs_review"

    # Call notes from pasted text.
    meeting_service.request_notes(db, meeting, pasted_notes=f"{CONTACT} wants goAML. {PHONE}")
    db.refresh(meeting)
    assert meeting.notes_status == "needs_review"

    # Proposal draft.
    rate_cards(db)
    proposal = proposal_service.create_proposal(db, opp, architect)
    version = proposal_service.get_version(db, proposal)
    assert proposal_service.generate(db, version.id) == "needs_review"

    # Signal scoring.
    signal = signal_service.create_signal(
        db,
        signal_type="manual",
        title="Secret Bank expands",
        text="New ERP",
        account=db.get(Account, opp.account_id),
    )
    signal_service.enqueue_ai(signal.id)
    db.refresh(signal)
    assert signal.ai_status == "needs_review"

    # Outreach: the AI first line and reply classification for a confidential lead.
    lead_account = db.get(Account, world["lead"].account_id)
    lead_account.confidential = True
    db.commit()
    seq = make_sequence(db, world["marketing"], world["product"], approve_by=world["director"])
    seq.personalize = True
    db.commit()
    outreach_service.enroll(
        db, seq, world["marketing"], mailbox_id=world["box"].id, lead_ids=[world["lead"].id]
    )
    make_due(db)
    assert outreach_sender.run_due(db, now=MONDAY_11)["simulated"] == 1
    raw = email_bytes("ali@gamma.example", "sales@novulabs.net", "Re", "<conf@g>")
    reply = outreach_replies.handle_inbound(db, world["box"], raw)
    assert reply is not None and reply.ai_status == "needs_review"

    # Next best action: refused unless the Admin listed a no-training provider (Section 7).
    if not admin_opt_in:
        with pytest.raises(AIUnavailable, match="confidential"):
            account_ai.suggest(db, opp.account_id)

    assert [str(c.get("system", c))[:60] for c in every_call(fake_providers)] == []


def test_brief_rerun_after_the_opportunity_is_marked_confidential(
    db, make_user, fake_providers, as_role
) -> None:
    """A brief re-run from the screen is refused once the opportunity is confidential."""
    client, architect = as_role("architect")
    opp = make_opp(db, architect, name="Rerun Bank")
    inquiry, _ = inquiry_service.create_inquiry(
        db, {"name": "Z", "email": "z@gmail.com", "message": "Hello"}, channel="phone"
    )
    inquiry.opportunity_id = opp.id
    opp.confidential = True
    db.commit()
    plenty(fake_providers)
    for p in fake_providers.values():  # the first brief, made before the flag was set
        p.calls.clear()
        p.embed_calls.clear()
    resp = client.post(f"/api/v1/inquiries/{inquiry.id}/brief")
    assert resp.status_code in (200, 202), resp.text
    db.expire_all()
    assert db.get(Inquiry, inquiry.id).brief_status == "needs_review"
    assert every_call(fake_providers) == []


def test_every_ai_call_goes_through_llm_service() -> None:
    """Only app/ai talks to AI providers, so the data-level check and the Redactor always run.
    The health check only pings the providers (no data)."""
    direct = {
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if not path.is_relative_to(APP / "ai")
        and re.search(r"app\.ai\.providers|from app\.ai import providers", path.read_text("utf-8"))
    }
    assert direct == {"api/v1/health.py"}
    health = (APP / "api/v1/health.py").read_text("utf-8")
    assert not re.search(r"\.(generate|transcribe|embed)\(", health)
    hosts = re.compile(r"generativelanguage\.googleapis\.com|api\.groq\.com")
    outside = [
        path.relative_to(APP).as_posix()
        for path in APP.rglob("*.py")
        if not path.is_relative_to(APP / "ai") and hosts.search(path.read_text("utf-8"))
    ]
    assert outside == ["core/config.py"]  # the default base URLs, read only by app/ai/providers


# ------------------------------------------------------------------ 2. the Redactor
def test_redactor_hides_cnic_and_restores_it() -> None:
    r = Redactor(["Sara Khan"])
    text = f"Sara Khan, CNIC {CNIC} (or 3520212345671), {PHONE}, {EMAIL}, {AMOUNT}, ref 2024-001"
    out = r.redact(text)
    for value in (CNIC, "3520212345671", PHONE, EMAIL, "Sara Khan", "4.5 million"):
        assert value not in out
    assert "[CNIC_1]" in out and "[CNIC_2]" in out and "ref 2024-001" in out
    assert r.restore(out) == text


def test_briefs_notes_and_proposals_pass_the_redactor(db, make_user, fake_providers) -> None:
    architect = make_user("architect")
    opp = make_opp(db, architect)  # contact Sara Khan, sara@meezan.example.pk
    pii = f"Contact {CONTACT}, {EMAIL}, mobile {PHONE}, CNIC {CNIC}, budget {AMOUNT}."

    # Brief: the inquiry message carries the personal data.
    for p in fake_providers.values():
        p.responses = [brief_json(matching_offers=[])]
    inquiry, _ = inquiry_service.create_inquiry(
        db,
        {"name": CONTACT, "email": EMAIL, "phone": PHONE, "message": f"Need goAML. {pii}"},
        channel="phone",
    )
    inquiry.opportunity_id = opp.id
    db.commit()
    db.refresh(inquiry)
    assert inquiry.brief_status == "done"
    brief_prompts = sent_text(fake_providers)

    # Call notes: pasted notes with the same data; the AI answers with a placeholder name.
    for p in fake_providers.values():
        p.calls, p.responses = [], [notes_json()]
    meeting = meeting_service.create_meeting(db, opp, {}, architect)
    meeting_service.request_notes(db, meeting, pasted_notes=f"Call went well. {pii}")
    db.refresh(meeting)
    assert meeting.notes_status == "done"
    # The placeholder is restored for people reading the notes ...
    assert meeting.notes["stakeholders"][0]["name"] == CONTACT
    notes_prompts = sent_text(fake_providers)

    # Proposal: built from the restored notes and the brief, so it must be redacted again.
    for p in fake_providers.values():
        p.calls, p.responses = [], [proposal_json()]
    rate_cards(db)
    proposal = proposal_service.create_proposal(db, opp, architect)
    version = proposal_service.get_version(db, proposal)
    assert proposal_service.generate(db, version.id) == "done"
    proposal_prompts = sent_text(fake_providers)

    for name, prompts in (
        ("brief", brief_prompts),
        ("notes", notes_prompts),
        ("proposal", proposal_prompts),
    ):
        assert prompts != "[]", f"{name}: no AI call made"
        for value in (EMAIL, PHONE, CNIC, CONTACT, "4.5 million"):
            assert value not in prompts, f"{name} sent {value!r} to the AI"
        assert "[CNIC_" in prompts and "[EMAIL_" in prompts, name
    # ... and the stored records still hold the real values for the team.
    assert db.scalar(select(Meeting.pasted_notes).where(Meeting.id == meeting.id)).count(CNIC)
