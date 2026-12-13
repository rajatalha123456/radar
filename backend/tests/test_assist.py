"""Architect Assist (AA-01..AA-08): inquiries from the website form, e-mail and manual entry,
research briefs, routing, NDAs, call transcription and notes, proposals with versions and
approval, exports, and the business-day SLA. Web pages are mocked with respx, DNS is faked,
and AI and Whisper answers come from scripted fake providers.
"""

import io
import json
import shutil
import socket
import struct
import wave
from datetime import date, datetime, timedelta
from decimal import Decimal
from email.message import EmailMessage
from typing import Any

import httpx
import pytest
import respx
from docx import Document
from sqlalchemy import select

from app.core.config import get_settings
from app.models.accounts import Account, Contact, Interaction, Opportunity
from app.models.assist import Holiday, Inquiry, Meeting, Proposal
from app.models.core import Notification, StoredFile, User
from app.models.kb import RateCard
from app.models.mail import Mailbox
from app.services import (
    account_service,
    brief_service,
    business_days,
    documents,
    file_service,
    inquiry_service,
    meeting_service,
    pipeline_service,
    proposal_service,
    sector_service,
)
from app.services.business_days import PKT, Calendar

SECRET = "test-webhook-secret-123"
HOOK = "/api/v1/inbound/inquiry"


# ------------------------------------------------------------------ helpers
def answer(fake_providers, *responses: str) -> None:
    for provider in fake_providers.values():
        provider.responses = list(responses)


def brief_json(**over: Any) -> str:
    out = {
        "company_summary": "Meezan Example Bank is a mid-sized Islamic bank with 300 branches.",
        "sector": "banking-fintech",
        "account_type": None,
        "likely_needs": ["Core banking integration", "AML screening"],
        "matching_offers": [{"kb_id": "kb:invented:1", "offer": "AML suite", "why": "fit"}],
        "history_summary": "",
        "questions_to_ask": ["Which core banking system do you run?"],
        "confidence": 0.7,
    }
    out.update(over)
    return json.dumps(out)


def notes_json(**over: Any) -> str:
    out = {
        "summary": "The bank wants a goAML reporting module linked to its core banking system.",
        "pain_points": ["Manual STR reporting takes two days"],
        "scope": ["goAML XML export", "Case management"],
        "integrations": ["Temenos T24"],
        "compliance_needs": ["SBP AML/CFT regulations"],
        "budget_signals": ["Budget approved for this financial year"],
        "timeline": "Live before June",
        "stakeholders": [{"name": "[PERSON_1]", "role": "Head of Compliance"}],
        "open_questions": ["Number of users"],
        "next_steps": ["Send proposal"],
    }
    out.update(over)
    return json.dumps(out)


def proposal_json(**over: Any) -> str:
    out = {
        "executive_summary": "NovuLabs proposes a goAML reporting module for the bank.",
        "understanding_of_needs": "Manual STR reporting is slow.",
        "solution": "A reporting module on top of the core banking data.\nDelivered in phases.",
        "scope_and_deliverables": ["goAML XML export", "Case management screens"],
        "work_breakdown": [
            {"phase": "Design", "task": "Architecture", "role": "Solution Architect", "hours": 40},
            {"phase": "Build", "task": "Export module", "role": "Senior Developer", "hours": 120},
            {"phase": "Build", "task": "Screens", "role": "senior developer", "hours": 40},
            {"phase": "Magic", "task": "Spells", "role": "Wizard", "hours": 5},
        ],
        "timeline": [{"phase": "Design", "weeks": 2}, {"phase": "Build", "weeks": 6}],
        "team": [{"role": "Solution Architect", "responsibility": "Design"}],
        "assumptions": ["Client provides test data"],
        "commercials": "50% on signing, 50% on go-live.",
        "support_model": "Three months of support included.",
        "kb_citations": ["kb:invented:9"],
    }
    out.update(over)
    return json.dumps(out)


def in_app(db, user: User, event_type: str) -> list[Notification]:
    db.expire_all()
    return list(
        db.scalars(
            select(Notification).where(
                Notification.user_id == user.id,
                Notification.type == event_type,
                Notification.channel == "in_app",
            )
        )
    )


def own_sector(db, slug: str, user: User) -> None:
    sector = sector_service.by_slug(db, [slug])[slug]
    sector_service.add_owner(db, sector, user.id)


def wav_bytes(seconds: float = 1.0, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<h", 0) * int(seconds * rate))
    return buf.getvalue()


def docx_text(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts += [c.text for c in row.cells]
    return "\n".join(parts)


def make_opp(db, user: User, *, confidential: bool = False, name: str = "Meezan Example Bank"):
    account = Account(
        name=name,
        normalized_name=account_service.normalize_name(name),
        city="Karachi",
        confidential=confidential,
        origin="manual",
    )
    db.add(account)
    db.flush()
    contact = Contact(
        account_id=account.id,
        name="Sara Khan",
        designation="Head of Compliance",
        email="sara@meezan.example.pk",
        data_source="test",
    )
    db.add(contact)
    db.flush()
    opp = pipeline_service.create_opportunity(
        db,
        {
            "account_id": account.id,
            "title": "goAML reporting",
            "stage": "lead",
            "source": "inbound",
            "primary_contact_id": contact.id,
            "owner_id": user.id,
        },
        user,
    )
    db.commit()
    return opp


def rate_cards(db) -> None:
    db.add_all(
        [
            RateCard(role="Solution Architect", rate_pkr=Decimal(10000), rate_usd=Decimal(60)),
            RateCard(role="Senior Developer", rate_pkr=Decimal(6000), rate_usd=Decimal(35)),
        ]
    )
    db.commit()


@pytest.fixture(autouse=True)
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """No real DNS lookups: every name resolves to a public address."""

    def fake(host: str, *args: Any, **kwargs: Any) -> list[Any]:
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]

    monkeypatch.setattr(brief_service.socket, "getaddrinfo", fake)


@pytest.fixture
def web():  # type: ignore[no-untyped-def]
    """Mocked web: pages[url] = (status, html); anything else (robots.txt too) is a 404."""
    pages: dict[str, tuple[int, str]] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        status, body = pages.get(str(request.url), (404, ""))
        return httpx.Response(status, text=body, headers={"content-type": "text/html"})

    with respx.mock(assert_all_called=False) as router:
        router.route().mock(side_effect=respond)
        yield pages


@pytest.fixture
def secret(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(get_settings(), "inquiry_webhook_secret", SECRET)
    return SECRET


# ------------------------------------------------------------------ AA-01 webhook
def test_webhook_off_without_secret_and_rejects_wrong_secret(client, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "inquiry_webhook_secret", None)
    resp = client.post(HOOK, json={"email": "a@b.pk", "name": "A"})
    assert resp.status_code == 503
    monkeypatch.setattr(get_settings(), "inquiry_webhook_secret", SECRET)
    resp = client.post(HOOK, json={"email": "a@b.pk"}, headers={"X-Webhook-Secret": "nope"})
    assert resp.status_code == 401


def test_webhook_creates_inquiry_account_contact_opportunity_and_brief(
    client, db, make_user, fake_providers, secret, web
) -> None:
    """Acceptance: the form creates the inquiry, account, contact and Lead opportunity, and the
    research brief appears (here at once: the queue runs inline)."""
    architect = make_user("architect", name="Ayesha Architect")
    make_user("architect", name="Bilal Busy")
    own_sector(db, "banking-fintech", architect)
    web["https://meezan.example.pk/"] = (
        200,
        "<html><head><title>Meezan Example Bank</title></head><body><nav>menu</nav>"
        "<p>Islamic banking for everyone.</p><a href='/about-us'>About us</a></body></html>",
    )
    web["https://meezan.example.pk/about-us"] = (200, "<p>Founded 2002, 300 branches.</p>")
    answer(fake_providers, brief_json())

    resp = client.post(
        HOOK,
        json={
            "name": "Sara Khan",
            "email": "Sara@Meezan.example.pk",
            "phone": "+92 300 1234567",
            "company": "Meezan Example Bank",
            "message": "We need a goAML reporting module for our core banking system.",
            "utm_source": "google",
        },
        headers={"X-Webhook-Secret": secret},
    )
    assert resp.status_code == 202, resp.text
    assert resp.json()["created"] is True
    inquiry = db.get(Inquiry, resp.json()["id"])
    assert inquiry.channel == "web_form" and inquiry.email == "sara@meezan.example.pk"
    assert inquiry.raw_payload["utm_source"] == "google"

    account = db.get(Account, inquiry.account_id)
    assert account.name == "Meezan Example Bank"
    assert account.website == "https://meezan.example.pk"
    contact = db.get(Contact, inquiry.contact_id)
    assert contact.email == "sara@meezan.example.pk" and contact.account_id == account.id
    opp = db.get(Opportunity, inquiry.opportunity_id)
    assert opp.stage == "lead" and opp.source == "inbound" and opp.owner_id == architect.id
    assert "banking-fintech" in sector_service.get_sectors(db, "account", account.id)

    # AA-03: routed to the architect who owns the sector, and told.
    assert inquiry.assigned_architect_id == architect.id and inquiry.status == "assigned"
    assert "Owns sector" in inquiry.routing_reason
    assert in_app(db, architect, "inquiry_assigned")

    # AA-02: the brief used the website (home and About pages) and the inquiry.
    assert inquiry.brief_status == "done", inquiry.brief_error
    assert inquiry.brief["company_summary"].startswith("Meezan Example Bank")
    assert inquiry.brief["website_read"] is True
    # The invented knowledge-base citation is dropped.
    assert inquiry.brief["matching_offers"] == []
    assert inquiry.brief["dropped_citations"] == ["kb:invented:1"]
    sent = json.dumps(
        [c for p in fake_providers.values() for c in p.calls],
        default=str,
    )
    assert "Islamic banking for everyone" in sent and "300 branches" in sent
    assert "menu" not in sent.split("Islamic banking")[0][-200:]
    assert in_app(db, architect, "brief_ready")

    # A repeated post of the same form does not create a second inquiry.
    again = client.post(
        HOOK,
        json={
            "name": "Sara Khan",
            "email": "sara@meezan.example.pk",
            "company": "Meezan Example Bank",
            "message": "We need a goAML reporting module for our core banking system.",
        },
        headers={"X-Webhook-Secret": secret},
    )
    assert again.status_code == 202 and again.json() == {
        "ok": True,
        "id": str(inquiry.id),
        "created": False,
    }


def test_webhook_accepts_form_encoded_plugin_fields(client, db, make_user, secret) -> None:
    make_user("architect")
    resp = client.post(
        HOOK,
        content="your-name=Ali+Raza&your-email=ali%40gmail.com&your-message=Need+an+ERP",
        headers={
            "X-Webhook-Secret": secret,
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    assert resp.status_code == 202, resp.text
    inquiry = db.get(Inquiry, resp.json()["id"])
    assert inquiry.name == "Ali Raza" and inquiry.message == "Need an ERP"
    # A personal e-mail domain is not a company website.
    assert inquiry.website is None
    account = db.get(Account, inquiry.account_id)
    assert account.name == "Ali Raza (individual)"
    # No AI key worked (no scripted answer): the brief waits for review.
    assert inquiry.brief_status in ("needs_review", "ai_unavailable", "pending")


def test_webhook_rejects_honeypot_and_missing_contact_details(client, secret) -> None:
    headers = {"X-Webhook-Secret": secret}
    spam = client.post(
        HOOK, json={"email": "x@y.pk", "name": "Bot", "_gotcha": "x"}, headers=headers
    )
    assert spam.status_code == 422
    nothing = client.post(HOOK, json={"name": "No Contact"}, headers=headers)
    assert nothing.status_code == 400


def test_webhook_rate_limited_per_ip(client, secret, monkeypatch) -> None:
    from app.api.v1 import inbound

    monkeypatch.setattr(inbound, "WEBHOOK_PER_HOUR", 2)
    headers = {"X-Webhook-Secret": secret}
    codes = [
        client.post(
            HOOK, json={"email": f"p{i}@gmail.com", "name": "P"}, headers=headers
        ).status_code
        for i in range(3)
    ]
    assert codes == [202, 202, 429]


def test_brief_never_fetches_internal_addresses(db, make_user, fake_providers) -> None:
    assert brief_service.public_url_error("http://127.0.0.1:6379/") is not None
    assert brief_service.public_url_error("http://10.0.0.5/") is not None
    assert brief_service.public_url_error("http://169.254.169.254/latest/") is not None
    assert brief_service.public_url_error("ftp://example.pk/") is not None
    assert brief_service.public_url_error("https://localhost/") is not None
    assert brief_service.public_url_error("https://meezan.example.pk/") is None

    make_user("architect")
    answer(fake_providers, brief_json(matching_offers=[]))
    inquiry, _ = inquiry_service.create_inquiry(
        db,
        {"name": "X", "email": "x@gmail.com", "website": "http://127.0.0.1:6379"},
        channel="phone",
    )
    db.refresh(inquiry)
    assert inquiry.brief_status == "done"
    assert inquiry.brief["website_read"] is False
    assert inquiry.brief["website_error"] == "Only websites on the standard ports are read"


@respx.mock
def test_fetch_site_refuses_redirect_to_internal_address() -> None:
    import asyncio

    respx.get("https://evil.example.pk/robots.txt").respond(404)
    respx.get("https://evil.example.pk/").respond(302, headers={"location": "http://10.1.2.3/"})
    internal = respx.get("http://10.1.2.3/").respond(200, text="secret")
    text, error = asyncio.run(brief_service.fetch_site("https://evil.example.pk/"))
    assert text == "" and "Refused" in (error or "") and not internal.called


# ------------------------------------------------------------------ AA-01 e-mail, manual
def _mail(sender: str, subject: str, body: str, msg_id: str = "<m1@x>") -> bytes:
    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = "info@novulabs.net"
    msg["Subject"] = subject
    msg["Message-ID"] = msg_id
    msg["Date"] = "Mon, 04 Jan 2027 10:00:00 +0500"
    msg.set_content(body)
    return msg.as_bytes()


def test_email_inquiry_and_filters(db, make_user) -> None:
    make_user("architect")
    box = Mailbox(
        email="info@novulabs.net",
        username="info@novulabs.net",
        secret_ref="MAILBOX_INFO_PASSWORD",
        purpose="inquiries",
        log_emails=False,
    )
    db.add(box)
    db.commit()
    raw = _mail("Imran Ali <imran@gmail.com>", "Website quote", "We need a new website.")
    inquiry = inquiry_service.from_email(db, box, raw)
    assert inquiry is not None and inquiry.channel == "email"
    assert inquiry.name == "Imran Ali" and "new website" in inquiry.message
    assert inquiry.received_at == datetime(2027, 1, 4, 10, 0, tzinfo=PKT)
    # The same message again, our own mail, auto-replies and follow-ups are skipped.
    assert inquiry_service.from_email(db, box, raw) is None
    own = _mail("Staff <staff@novulabs.net>", "Hi", "x", "<m2@x>")
    assert inquiry_service.from_email(db, box, own) is None
    auto = _mail("imran2@gmail.com", "Out of office", "x", "<m3@x>")
    assert inquiry_service.from_email(db, box, auto) is None
    follow = _mail("Imran Ali <imran@gmail.com>", "Re: Website quote", "more", "<m4@x>")
    assert inquiry_service.from_email(db, box, follow) is None
    assert db.scalar(select(Interaction.id).where(Interaction.account_id == inquiry.account_id))


def test_manual_inquiry_routing_and_reply_draft(as_role, db, make_user, login) -> None:
    busy = make_user("architect", name="Busy Architect", email="busy@novulabs.net")
    free = make_user(
        "architect",
        name="Free Architect",
        email="free@novulabs.net",
        booking_url="https://cal.com/free-architect",
    )
    make_opp(db, busy)  # one open opportunity: Busy has more work
    client, _ = as_role("architect")
    resp = client.post(
        "/api/v1/inquiries",
        json={
            "channel": "whatsapp_manual",
            "name": "Hamza",
            "phone": "+92 321 0000000",
            "company": "Hamza Traders",
            "message": "Need inventory software",
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    # No architect owns the sector: the least busy architect gets it.
    assert body["assigned_architect_id"] == str(free.id)
    assert "least busy" in body["routing_reason"]
    draft = client.get(f"/api/v1/inquiries/{body['id']}/reply-draft").json()["text"]
    assert "Dear Hamza," in draft and "https://cal.com/free-architect" in draft

    # Reassign by hand moves the opportunity too.
    resp = client.patch(
        f"/api/v1/inquiries/{body['id']}", json={"assigned_architect_id": str(busy.id)}
    )
    assert resp.status_code == 200 and resp.json()["architect_name"] == "Busy Architect"
    opp = db.get(Opportunity, body["opportunity_id"])
    db.refresh(opp)
    assert opp.owner_id == busy.id
    listing = client.get("/api/v1/inquiries", params={"q": "Hamza"}).json()
    assert listing["total"] == 1 and listing["items"][0]["account_name"] == "Hamza Traders"


def test_no_architect_tells_directors(db, make_user) -> None:
    director = make_user("director")
    inquiry, _ = inquiry_service.create_inquiry(
        db, {"name": "Z", "email": "z@gmail.com"}, channel="phone"
    )
    assert inquiry.assigned_architect_id is None and inquiry.status == "new"
    assert any("please assign" in n.title for n in in_app(db, director, "inquiry_assigned"))


def test_booking_link_must_be_https(as_role) -> None:
    client, _ = as_role("architect")
    bad = client.patch("/api/v1/users/me/booking-link", json={"booking_url": "http://x"})
    assert bad.status_code == 422
    ok = client.patch("/api/v1/users/me/booking-link", json={"booking_url": "https://cal.com/me"})
    assert ok.status_code == 200 and ok.json()["booking_url"] == "https://cal.com/me"


# ------------------------------------------------------------------ AA-04 NDA
def test_nda_from_template_with_fields_and_status(as_role, db) -> None:
    client, user = as_role("architect")
    opp = make_opp(db, user)
    resp = client.post(f"/api/v1/opportunities/{opp.id}/nda", json={"fields": {}})
    assert resp.status_code == 201, resp.text
    nda = resp.json()
    assert nda["status"] == "draft"
    assert nda["fields"]["client_name"] == "Meezan Example Bank"
    assert nda["fields"]["contact_name"] == "Sara Khan"
    stored = db.get(StoredFile, nda["file_id"])
    assert stored.mime_type == file_service.DOCX_MIME
    text = docx_text(file_service.read_bytes(stored))
    assert "Meezan Example Bank, Karachi" in text
    assert "NovuLabs, I-10/3, Islamabad, Pakistan" in text
    assert "Sara Khan, Head of Compliance (sara@meezan.example.pk)" in text
    assert "{{" not in text and "{%" not in text

    assert client.patch(f"/api/v1/ndas/{nda['id']}", json={"status": "sent"}).status_code == 200
    signed = client.post(
        f"/api/v1/ndas/{nda['id']}/signed",
        files={"file": ("signed.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")},
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] == "signed" and signed.json()["signed_file_id"]
    db.refresh(opp)
    assert opp.stage == "nda_signed"
    back = client.patch(f"/api/v1/ndas/{nda['id']}", json={"status": "draft"})
    assert back.status_code == 400


def test_nda_escapes_field_values(db, make_user) -> None:
    user = make_user("architect")
    opp = make_opp(db, user, name="A & B <Traders>")
    from app.services import nda_service

    nda = nda_service.generate(db, opp, user)
    text = docx_text(file_service.read_bytes(db.get(StoredFile, nda.file_id)))
    assert "A & B <Traders>" in text


# ------------------------------------------------------------------ AA-05 meetings
def test_held_discovery_call_starts_sla_and_moves_stage(as_role, db) -> None:
    client, user = as_role("architect")
    opp = make_opp(db, user)
    held = datetime(2027, 1, 7, 10, 0, tzinfo=PKT)  # a Thursday
    resp = client.post(
        f"/api/v1/opportunities/{opp.id}/meetings",
        json={
            "type": "discovery",
            "held_at": held.isoformat(),
            "attendees": [{"name": "Sara Khan", "role": "Compliance", "side": "client"}],
        },
    )
    assert resp.status_code == 201, resp.text
    db.refresh(opp)
    assert opp.stage == "discovery_call"
    proposal = db.scalar(select(Proposal).where(Proposal.opportunity_id == opp.id))
    # Five business days later, skipping the weekend: next Thursday, same time.
    assert proposal.sla_due_at.astimezone(PKT) == datetime(2027, 1, 14, 10, 0, tzinfo=PKT)
    # A follow-up call does not restart the clock.
    client.post(
        f"/api/v1/opportunities/{opp.id}/meetings",
        json={"type": "follow_up", "held_at": (held + timedelta(days=1)).isoformat()},
    )
    db.refresh(proposal)
    assert proposal.sla_start_at.astimezone(PKT) == held


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_recording_split_transcribed_and_turned_into_notes(
    as_role, db, fake_providers, monkeypatch
) -> None:
    """Acceptance (scaled down): a recording is split with ffmpeg, each part transcribed
    with Whisper, and the transcript turned into structured notes."""
    monkeypatch.setattr(meeting_service, "SEGMENT_SECONDS", 1)
    client, user = as_role("architect")
    opp = make_opp(db, user)
    meeting = client.post(f"/api/v1/opportunities/{opp.id}/meetings", json={}).json()
    fake_providers["groq"].transcripts = [
        "Assalam o alaikum, hum goAML module chahte hain.",
        "We use Temenos T24.",
        "Budget is approved.",
    ]
    answer(fake_providers, notes_json())
    resp = client.post(
        f"/api/v1/meetings/{meeting['id']}/recording",
        files={"file": ("call.wav", wav_bytes(3.0), "audio/wav")},
    )
    assert resp.status_code == 202, resp.text
    got = client.get(f"/api/v1/meetings/{meeting['id']}").json()
    calls = fake_providers["groq"].transcribe_calls
    assert len(calls) >= 3 and all(c["filename"].endswith(".mp3") for c in calls)
    assert all(c["model"] == "whisper-large-v3-turbo" for c in calls)
    assert got["transcript_status"] == "done", got["ai_error"]
    assert got["transcript"].startswith("Assalam o alaikum") and "Temenos T24" in got["transcript"]
    assert got["notes_status"] == "done", got["ai_error"]
    assert got["notes"]["integrations"] == ["Temenos T24"]
    # The transcript went to the AI redacted, never the audio.
    sent = json.dumps([c for p in fake_providers.values() for c in p.calls], default=str)
    assert "Temenos T24" in sent


def test_recording_without_ffmpeg_sends_small_file_as_is(
    db, make_user, fake_providers, monkeypatch
) -> None:
    monkeypatch.setattr(meeting_service, "ffmpeg_path", lambda: None)
    user = make_user("architect")
    opp = make_opp(db, user)
    meeting = meeting_service.create_meeting(db, opp, {}, user)
    fake_providers["groq"].transcripts = ["Short call."]
    answer(fake_providers, notes_json(summary="Short call about goAML."))
    meeting_service.attach_recording(db, meeting, wav_bytes(1.0), "call.wav")
    db.refresh(meeting)
    calls = fake_providers["groq"].transcribe_calls
    assert len(calls) == 1 and calls[0]["filename"] == "recording.wav"
    assert meeting.transcript == "Short call." and meeting.notes_status == "done"


def test_recording_rejects_non_audio_and_confidential(as_role, db) -> None:
    client, user = as_role("architect")
    opp = make_opp(db, user)
    meeting = client.post(f"/api/v1/opportunities/{opp.id}/meetings", json={}).json()
    bad = client.post(
        f"/api/v1/meetings/{meeting['id']}/recording",
        files={"file": ("call.wav", b"%PDF-1.4 not audio", "audio/wav")},
    )
    assert bad.status_code == 415
    secret_opp = make_opp(db, user, confidential=True, name="Secret Co")
    m2 = client.post(f"/api/v1/opportunities/{secret_opp.id}/meetings", json={}).json()
    refused = client.post(
        f"/api/v1/meetings/{m2['id']}/recording",
        files={"file": ("call.wav", wav_bytes(), "audio/wav")},
    )
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "confidential"


def test_pasted_notes_become_structured_notes_and_quota_waits(as_role, db, fake_providers) -> None:
    client, user = as_role("architect")
    opp = make_opp(db, user)
    meeting = client.post(f"/api/v1/opportunities/{opp.id}/meetings", json={}).json()
    empty = client.post(f"/api/v1/meetings/{meeting['id']}/notes", json={})
    assert empty.status_code == 400
    answer(fake_providers, notes_json())
    resp = client.post(
        f"/api/v1/meetings/{meeting['id']}/notes",
        json={"pasted_notes": "Sara Khan wants goAML. Uses T24. Budget ok."},
    )
    assert resp.status_code == 202
    got = client.get(f"/api/v1/meetings/{meeting['id']}").json()
    assert got["notes_status"] == "done" and got["notes"]["pain_points"]
    # Names are redacted before the AI sees the notes (Section 7).
    sent = json.dumps([c for p in fake_providers.values() for c in p.calls], default=str)
    assert "Sara Khan" not in sent
    edited = client.put(
        f"/api/v1/meetings/{meeting['id']}/notes", json={"notes": {"timeline": "Q3"}}
    ).json()
    assert edited["notes"]["timeline"] == "Q3" and edited["notes"]["edited"] is True


# ------------------------------------------------------------------ AA-06/07 proposals
def _proposal_ready(client, db, user, fake_providers) -> tuple[Opportunity, dict[str, Any]]:
    rate_cards(db)
    opp = make_opp(db, user)
    meeting = client.post(
        f"/api/v1/opportunities/{opp.id}/meetings",
        json={"held_at": datetime(2027, 1, 7, 10, 0, tzinfo=PKT).isoformat()},
    ).json()
    answer(fake_providers, notes_json())
    client.post(f"/api/v1/meetings/{meeting['id']}/notes", json={"pasted_notes": "goAML"})
    answer(fake_providers, proposal_json())
    resp = client.post(f"/api/v1/opportunities/{opp.id}/proposals", json={"generate": True})
    assert resp.status_code == 201, resp.text
    return opp, resp.json()


def test_proposal_draft_estimate_from_rate_card(as_role, db, fake_providers) -> None:
    client, user = as_role("architect")
    _opp, proposal = _proposal_ready(client, db, user, fake_providers)
    v1 = proposal["versions"][0]
    assert proposal["current_version"] == 1 and v1["ai_status"] == "done", v1["ai_error"]
    assert v1["content"]["executive_summary"].startswith("NovuLabs proposes")
    # Invented citations are removed.
    assert v1["content"]["kb_citations"] == []
    est = v1["estimate"]
    rows = {r["role"]: r for r in est["rows"]}
    assert est["currency"] == "PKR"
    assert rows["Solution Architect"]["amount"] == 400000
    # Two lines for the same role (any case) are added up.
    assert rows["Senior Developer"]["hours"] == 160 and rows["Senior Developer"]["amount"] == 960000
    assert est["unknown_roles"] == ["Wizard"] and rows["Wizard"]["amount"] is None
    assert est["total"] == 1360000
    # The AI was given the rate card roles and the call notes.
    sent = json.dumps([c for p in fake_providers.values() for c in p.calls], default=str)
    assert "Solution Architect" in sent and "Temenos T24" in sent


def test_proposal_edit_submit_return_approve_and_send(
    as_role, db, fake_providers, make_user, login
) -> None:
    """Acceptance: a draft goes through submit and approve; only an approved version can be
    marked Sent."""
    client, architect = as_role("architect")
    director = make_user("director", name="Dana Director")
    opp, proposal = _proposal_ready(client, db, architect, fake_providers)
    pid = proposal["id"]

    edited = client.patch(
        f"/api/v1/proposals/{pid}/versions/1",
        json={
            "content": {
                "work_breakdown": [
                    {"phase": "Build", "task": "All", "role": "Senior Developer", "hours": 10}
                ]
            }
        },
    )
    assert edited.status_code == 200 and edited.json()["estimate"]["total"] == 60000
    not_yet = client.post(f"/api/v1/proposals/{pid}/sent")
    assert not_yet.status_code == 409 and not_yet.json()["error"]["code"] == "not_approved"
    assert client.post(f"/api/v1/proposals/{pid}/approve", json={}).status_code == 403

    submitted = client.post(f"/api/v1/proposals/{pid}/submit")
    assert submitted.status_code == 200 and submitted.json()["status"] == "in_review"
    assert in_app(db, director, "proposal_review")
    locked = client.patch(f"/api/v1/proposals/{pid}/versions/1", json={"content": {}})
    assert locked.status_code == 409

    login(director)
    no_comment = client.post(f"/api/v1/proposals/{pid}/return", json={})
    assert no_comment.status_code == 400
    returned = client.post(f"/api/v1/proposals/{pid}/return", json={"comments": "Add AMC."})
    assert returned.status_code == 200 and returned.json()["status"] == "draft"
    assert returned.json()["versions"][0]["review_comments"] == "Add AMC."
    assert in_app(db, architect, "proposal_decision")
    # A Director approves; they do not edit.
    assert client.post(f"/api/v1/proposals/{pid}/versions", json={}).status_code == 403

    login(architect)
    v2 = client.post(
        f"/api/v1/proposals/{pid}/versions",
        json={"content": {"support_model": "AMC at 15% a year."}},
    )
    assert v2.status_code == 201 and v2.json()["current_version"] == 2
    latest = v2.json()["versions"][0]
    assert latest["version"] == 2 and latest["content"]["support_model"] == "AMC at 15% a year."
    assert latest["content"]["executive_summary"].startswith("NovuLabs proposes")
    client.post(f"/api/v1/proposals/{pid}/submit")

    login(director)
    approved = client.post(f"/api/v1/proposals/{pid}/approve", json={"comments": "Good."})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    assert approved.json()["versions"][0]["approved_at"]

    login(architect)
    sent = client.post(f"/api/v1/proposals/{pid}/sent")
    assert sent.status_code == 200 and sent.json()["status"] == "sent"
    assert sent.json()["sla"]["running"] is False
    db.refresh(opp)
    assert opp.stage == "proposal"
    again = client.post(f"/api/v1/proposals/{pid}/versions", json={})
    assert again.status_code == 409
    won = client.post(f"/api/v1/proposals/{pid}/outcome", json={"outcome": "accepted"})
    assert won.status_code == 200 and won.json()["status"] == "accepted"
    db.refresh(opp)
    assert opp.stage == "negotiation"


def test_proposal_export_docx_and_pdf(as_role, db, fake_providers, make_user) -> None:
    """Acceptance: the draft exports to DOCX and PDF in the NovuLabs template."""
    client, user = as_role("architect")
    _opp, proposal = _proposal_ready(client, db, user, fake_providers)
    pid = proposal["id"]
    docx = client.post(f"/api/v1/proposals/{pid}/export", params={"format": "docx"})
    assert docx.status_code == 200, docx.text
    data = client.get(f"/api/v1/files/{docx.json()['file_id']}").content
    text = docx_text(data)
    assert "Proposal for Meezan Example Bank (DRAFT, not approved)" in text
    assert "Prepared for Meezan Example Bank by NovuLabs" in text
    assert "Executive summary" in text and "goAML XML export" in text
    assert "Total: PKR 1,360,000" in text and "Not priced (not in the rate card): Wizard" in text
    assert "{{" not in text

    pdf = client.post(f"/api/v1/proposals/{pid}/export", params={"format": "pdf"})
    assert pdf.status_code == 200
    pdf_bytes = client.get(f"/api/v1/files/{pdf.json()['file_id']}").content
    assert pdf_bytes.startswith(b"%PDF")
    import pymupdf

    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        pdf_text = "".join(page.get_text() for page in doc)
    assert "Meezan Example Bank" in pdf_text and "1,360,000" in pdf_text
    bad = client.post(f"/api/v1/proposals/{pid}/export", params={"format": "exe"})
    assert bad.status_code == 422

    # Marketing has no access to proposals, files included.
    marketing = make_user("marketing")
    from tests.conftest import PASSWORD

    client.post("/api/v1/auth/login", json={"email": marketing.email, "password": PASSWORD})
    assert client.get(f"/api/v1/files/{docx.json()['file_id']}").status_code == 403
    assert client.get(f"/api/v1/proposals/{pid}").status_code == 403


def test_confidential_opportunity_is_not_drafted_by_ai(as_role, db, fake_providers) -> None:
    client, user = as_role("architect")
    opp = make_opp(db, user, confidential=True)
    resp = client.post(f"/api/v1/opportunities/{opp.id}/proposals", json={"generate": True})
    assert resp.status_code == 201
    assert resp.json()["versions"][0]["ai_status"] == "needs_review"
    assert not any(p.calls for p in fake_providers.values())


# ------------------------------------------------------------------ AA-08 SLA
def test_calendar_skips_weekends_and_holidays() -> None:
    cal = Calendar([5, 6], [date(2027, 1, 11)])  # Monday 11 January is a holiday
    thursday = datetime(2027, 1, 7, 10, 0, tzinfo=PKT)
    assert cal.add(thursday, 5) == datetime(2027, 1, 15, 10, 0, tzinfo=PKT)
    saturday = datetime(2027, 1, 9, 15, 0, tzinfo=PKT)
    # A call on a weekend starts the clock at 00:00 on the next business day.
    assert cal.clock_start(saturday) == datetime(2027, 1, 12, 0, 0, tzinfo=PKT)
    assert cal.add(saturday, 5) == datetime(2027, 1, 19, 0, 0, tzinfo=PKT)
    assert cal.elapsed(thursday, datetime(2027, 1, 7, 18, 0, tzinfo=PKT)) == 0
    assert cal.elapsed(thursday, datetime(2027, 1, 12, 9, 0, tzinfo=PKT)) == 2


def test_sla_alerts_day_3_and_4_then_breach(db, make_user) -> None:
    """Acceptance: the timer respects weekends and holidays and alerts on day 3 and day 4."""
    architect = make_user("architect")
    director = make_user("director")
    db.add(Holiday(date=date(2027, 1, 11), name="Test holiday"))
    db.commit()
    opp = make_opp(db, architect)
    meeting = meeting_service.create_meeting(db, opp, {}, architect)
    meeting_service.mark_held(db, meeting, datetime(2027, 1, 7, 10, 0, tzinfo=PKT), architect)
    proposal = proposal_service.for_opportunity(db, opp.id)
    assert proposal.sla_due_at.astimezone(PKT) == datetime(2027, 1, 15, 10, 0, tzinfo=PKT)

    def check(when: datetime) -> dict[str, int]:
        return proposal_service.check_sla(db, when)

    # Fri 8 = day 1, Mon 11 holiday, Tue 12 = day 2, Wed 13 = day 3, Thu 14 = day 4.
    assert check(datetime(2027, 1, 12, 12, 0, tzinfo=PKT)) == {"alerts": 0, "breaches": 0}
    assert check(datetime(2027, 1, 13, 9, 0, tzinfo=PKT)) == {"alerts": 1, "breaches": 0}
    assert check(datetime(2027, 1, 13, 17, 0, tzinfo=PKT)) == {"alerts": 0, "breaches": 0}
    assert check(datetime(2027, 1, 14, 9, 0, tzinfo=PKT)) == {"alerts": 1, "breaches": 0}
    titles = [n.title for n in in_app(db, architect, "proposal_sla")]
    assert any("day 3" in t for t in titles) and any("day 4" in t for t in titles)
    assert len(in_app(db, director, "proposal_sla")) == 2
    assert check(datetime(2027, 1, 15, 9, 59, tzinfo=PKT))["breaches"] == 0
    assert check(datetime(2027, 1, 15, 10, 1, tzinfo=PKT)) == {"alerts": 0, "breaches": 1}
    db.refresh(proposal)
    assert proposal.sla_breached and proposal.sla_alerts == [3, 4]
    assert any("breached" in n.title for n in in_app(db, director, "proposal_sla"))
    assert check(datetime(2027, 1, 18, 10, 0, tzinfo=PKT))["breaches"] == 0


def test_sla_job_is_registered(as_role) -> None:
    client, _ = as_role("admin")
    names = {j["name"] for j in client.get("/api/v1/jobs").json()}
    assert {"proposal_sla_check", "inquiry_brief_pending"} <= names
    resp = client.post("/api/v1/jobs/run", json={"job_name": "proposal_sla_check"})
    assert resp.status_code == 202, resp.text


# ------------------------------------------------------------------ permissions, admin
def test_permissions_matrix_for_architect_assist(as_role, login, make_user) -> None:
    client, _ = as_role("marketing")
    assert client.get("/api/v1/inquiries").status_code == 403
    bd = make_user("bd_executive")
    login(bd)
    assert client.get("/api/v1/inquiries").status_code == 200
    created = client.post("/api/v1/inquiries", json={"name": "X", "phone": "1"})
    assert created.status_code == 403
    coordinator = make_user("bid_coordinator")
    login(coordinator)
    assert client.get("/api/v1/holidays").status_code == 200
    assert (
        client.post(
            "/api/v1/holidays", json={"date": "2027-03-23", "name": "Pakistan Day"}
        ).status_code
        == 403
    )


def test_holidays_and_templates_admin(as_role, db) -> None:
    client, _ = as_role("admin")
    resp = client.post("/api/v1/holidays", json={"date": "2027-03-23", "name": "Pakistan Day"})
    assert resp.status_code == 201
    dup = client.post("/api/v1/holidays", json={"date": "2027-03-23", "name": "Again"})
    assert dup.status_code == 409
    assert date(2027, 3, 23) in business_days.calendar(db).holidays
    assert client.delete(f"/api/v1/holidays/{resp.json()['id']}").status_code == 204

    templates = client.get("/api/v1/architect-assist/templates").json()
    assert {t["kind"]: t["custom"] for t in templates} == {"nda": False, "proposal": False}
    builtin = client.get("/api/v1/architect-assist/templates/nda/download")
    assert builtin.status_code == 200 and builtin.content[:2] == b"PK"

    broken = documents.default_nda_template()
    doc = Document(io.BytesIO(broken))
    doc.add_paragraph("{% if %}")
    out = io.BytesIO()
    doc.save(out)
    rejected = client.post(
        "/api/v1/architect-assist/templates/nda",
        files={"file": ("nda.docx", out.getvalue(), file_service.DOCX_MIME)},
    )
    assert rejected.status_code == 400 and rejected.json()["error"]["code"] == "template_error"
    not_docx = client.post(
        "/api/v1/architect-assist/templates/nda",
        files={"file": ("nda.pdf", b"%PDF-1.4\n%%EOF", "application/pdf")},
    )
    assert not_docx.status_code == 415

    custom = Document(io.BytesIO(documents.default_nda_template()))
    custom.add_paragraph("NOVULABS CUSTOM CLAUSE for {{ client_name }}")
    buf = io.BytesIO()
    custom.save(buf)
    ok = client.post(
        "/api/v1/architect-assist/templates/nda",
        files={"file": ("NovuLabs NDA.docx", buf.getvalue(), file_service.DOCX_MIME)},
    )
    assert ok.status_code == 200 and ok.json()["custom"] is True
    text = docx_text(
        documents.render(
            documents.template_bytes(db, "nda"),
            {**documents.SAMPLE_CONTEXT["nda"], "client_name": "Zeta"},
        )
    )
    assert "NOVULABS CUSTOM CLAUSE for Zeta" in text
    reset = client.delete("/api/v1/architect-assist/templates/nda")
    assert reset.json()["custom"] is False


def test_workspace_brings_everything_together(as_role, db, fake_providers) -> None:
    client, user = as_role("architect")
    opp, _proposal = _proposal_ready(client, db, user, fake_providers)
    client.post(f"/api/v1/opportunities/{opp.id}/nda", json={})
    ws = client.get(f"/api/v1/opportunities/{opp.id}/workspace")
    assert ws.status_code == 200, ws.text
    body = ws.json()
    assert body["account"]["name"] == "Meezan Example Bank"
    assert body["contact"]["name"] == "Sara Khan"
    assert len(body["meetings"]) == 1 and len(body["ndas"]) == 1
    assert body["proposal"]["sla"]["business_days"] == 5
    assert body["can_write"] is True and body["can_approve"] is False
    assert db.scalar(select(Meeting.id).where(Meeting.opportunity_id == opp.id))
