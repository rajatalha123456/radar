"""Pilot support (docs/NEXT-STEPS.md): ENG-02 mail setup, ENG-03 feedback, ENG-04 usage report,
ENG-05 speed to lead, ENG-06 test alert, ENG-07 uptime check, ENG-08 data-safety report.

Everything is mocked: no real SMTP, IMAP, Telegram or website is contacted (BRD Section 13).
"""

import base64
import contextlib
import imaplib
import json
import smtplib
import ssl
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.db import utcnow
from app.models.assist import Inquiry
from app.models.core import AuditLog, Notification
from app.models.mail import Mailbox
from app.models.pilot import Feedback, PageView
from app.notifications import channels
from app.services import (
    account_service,
    inquiry_service,
    mail_errors,
    mailbox_service,
    notification_service,
    safety_check,
    settings_service,
    usage_service,
)
from tests.test_account_map import FakeImap
from tests.test_tenders_api import make_tender

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
)


# ------------------------------------------------------------------ ENG-02: mail errors
@pytest.mark.parametrize(
    ("exc", "needle"),
    [
        (smtplib.SMTPAuthenticationError(535, b"bad credentials"), "username or password"),
        (imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Authentication failed."), "username"),
        (OSError(11001, "getaddrinfo failed"), "Could not connect"),
        (ssl.SSLError("WRONG_VERSION_NUMBER"), "465"),
        (smtplib.SMTPServerDisconnected("Connection unexpectedly closed"), "SSL setting"),
        (smtplib.SMTPSenderRefused(550, b"not allowed", "x@y"), "From address"),
    ],
)
def test_mail_failures_are_explained(exc: Exception, needle: str) -> None:
    message = mail_errors.describe(exc, "SMTP", "mail.test", 465)
    assert needle in message
    assert type(exc).__name__ in message  # the technical detail stays, after the advice


def test_smtp_login_failure_is_a_clear_channel_error(monkeypatch, make_user) -> None:
    class Rejects:
        def __enter__(self) -> "Rejects":
            return self

        def __exit__(self, *a: Any) -> bool:
            return False

        def login(self, *a: Any) -> None:
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Authentication failed")

    monkeypatch.setattr(channels, "smtp_connect", lambda: Rejects())
    monkeypatch.setattr(get_settings(), "smtp_username", "radar@novulabs.net")
    monkeypatch.setattr(get_settings(), "smtp_password", "wrong")
    with pytest.raises(channels.ChannelError) as err:
        channels.send_email("a@novulabs.net", "Subject", "Body")
    assert "username or password is wrong" in str(err.value)


def test_smtp_ssl_port_465_uses_implicit_tls(monkeypatch) -> None:
    used: list[str] = []

    class Plain:
        def __init__(self, *a: Any, **k: Any) -> None:
            used.append("plain")

        def starttls(self, **k: Any) -> None:
            used.append("starttls")

    class Ssl:
        def __init__(self, host: str, port: int, **k: Any) -> None:
            used.append(f"ssl:{port}:{'context' in k}")

    monkeypatch.setattr(smtplib, "SMTP", Plain)
    monkeypatch.setattr(smtplib, "SMTP_SSL", Ssl)
    s = get_settings()
    monkeypatch.setattr(s, "smtp_host", "mail.test")
    monkeypatch.setattr(s, "smtp_port", 465)
    monkeypatch.setattr(s, "smtp_ssl", True)
    channels._smtp_connect()
    assert used == ["ssl:465:True"]  # certificate checking context is passed
    used.clear()
    monkeypatch.setattr(s, "smtp_ssl", False)
    monkeypatch.setattr(s, "smtp_port", 587)
    channels._smtp_connect()
    assert used == ["plain", "starttls"]


def test_admin_can_send_a_test_email_and_sees_the_failure(as_role, monkeypatch) -> None:
    client, admin = as_role("admin")
    sent: list[tuple[str, str]] = []
    monkeypatch.setattr(
        channels, "send_email", lambda to, subject, body: sent.append((to, subject))
    )
    resp = client.post("/api/v1/mail/smtp/test")
    assert resp.status_code == 200 and sent == [(admin.email, "[Novu Deal Radar] Test e-mail")]

    def fail(*a: Any) -> None:
        raise channels.ChannelError("Login failed: the username or password is wrong.")

    monkeypatch.setattr(channels, "send_email", fail)
    resp = client.post("/api/v1/mail/smtp/test")
    assert resp.status_code == 502 and "password is wrong" in resp.json()["error"]["message"]


def test_smtp_status_never_shows_the_password(as_role, monkeypatch) -> None:
    client, _ = as_role("director")  # Settings R
    monkeypatch.setattr(get_settings(), "smtp_password", "s3cret-value")
    body = client.get("/api/v1/mail/smtp").json()
    assert body["password_set"] is True and "s3cret-value" not in json.dumps(body)
    assert body["alerts_per_hour"] == 50
    assert as_role("marketing")[0].get("/api/v1/mail/smtp").status_code == 403


def test_imap_connection_test_reports_wrong_password(db, as_role, monkeypatch) -> None:
    client, _ = as_role("admin")
    box = client.post(
        "/api/v1/mailboxes",
        json={"email": "info@novulabs.net", "imap_host": "imap.test", "secret_ref": "MB_PASSWORD"},
    ).json()
    monkeypatch.setenv("MB_PASSWORD", "wrong")

    class Rejecting(FakeImap):
        def login(self, user: str, password: str) -> Any:
            return "NO", [b"[AUTHENTICATIONFAILED] Authentication failed."]

    monkeypatch.setattr(mailbox_service, "connect", lambda h, p: Rejecting({}))
    resp = client.post(f"/api/v1/mailboxes/{box['id']}/test")
    assert resp.status_code == 502
    assert "username or password is wrong" in resp.json()["error"]["message"]
    assert "wrong" in client.get("/api/v1/mailboxes").json()[0]["last_error"]

    monkeypatch.setattr(mailbox_service, "connect", lambda h, p: FakeImap({1: b"x", 2: b"y"}))
    ok = client.post(f"/api/v1/mailboxes/{box['id']}/test").json()
    assert ok["ok"] and "INBOX: 2 messages" in ok["message"]
    assert client.get("/api/v1/mailboxes").json()[0]["last_error"] is None


def test_mailbox_without_password_says_which_variable(db, as_role, monkeypatch) -> None:
    client, _ = as_role("admin")
    box = client.post(
        "/api/v1/mailboxes",
        json={"email": "info@novulabs.net", "imap_host": "imap.test", "secret_ref": "MB_NONE"},
    ).json()
    monkeypatch.delenv("MB_NONE", raising=False)
    resp = client.post(f"/api/v1/mailboxes/{box['id']}/test")
    assert resp.status_code == 502 and "MB_NONE" in resp.json()["error"]["message"]


def test_alert_emails_wait_when_the_hourly_limit_is_reached(db, make_user, monkeypatch) -> None:
    """System sending limit below Hostidium's hourly limit (ENG-02): extra alerts wait."""
    sent: list[str] = []

    class Capture:
        name = "email"

        def is_configured(self) -> bool:
            return True

        def send(self, user: Any, n: Notification) -> None:
            sent.append(n.title)

    monkeypatch.setattr(notification_service, "channel_registry", lambda: {"email": Capture()})
    queued: list[Any] = []
    monkeypatch.setattr(notification_service, "enqueue", queued.append)
    settings_service.update(db, {"mail": {"alerts_per_hour": 2}})
    user = make_user()
    for i in range(3):
        notification_service.notify(db, user, event_type="test", title=f"n{i}", channels=["email"])
    results = [notification_service.deliver(db, nid) for nid in queued]
    assert [r.status for r in results] == ["sent", "sent", "deferred"]
    assert sent == ["n0", "n1"]
    assert "limit" in (results[2].error or "")
    # An hour later it goes out: the deferred one is not marked failed or lost.
    for n in results[:2]:
        n.sent_at = utcnow() - timedelta(hours=2)
    db.commit()
    assert notification_service.deliver(db, results[2].id).status == "sent"


# ------------------------------------------------------------------ ENG-03: feedback
def send_feedback(client: Any, **extra: Any) -> Any:
    data = {
        "text": "The Go/No-Go button does nothing",
        "page_url": "/tenders/abc",
        "kind": "problem",
    }
    data.update(extra.pop("data", {}))
    return client.post("/api/v1/feedback", data=data, **extra)


def test_any_user_reports_a_problem_in_one_call(db, as_role, make_user) -> None:
    admin = make_user("admin")
    client, user = as_role("marketing")
    resp = send_feedback(client, data={"page_url": "https://evil.example/tenders/1?tab=x"})
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["status"] == "new" and body["user_email"] == user.email
    assert body["page_url"] == "/tenders/1?tab=x"  # only the path is kept
    item = db.get(Feedback, body["id"])
    assert item and item.user_id == user.id
    alert = db.scalar(
        select(Notification).where(
            Notification.user_id == admin.id, Notification.type == "feedback"
        )
    )
    assert alert and alert.link == "/admin/feedback"


def test_feedback_with_screenshot_and_validation(db, as_role) -> None:
    client, _ = as_role("bd_executive")
    ok = send_feedback(client, files={"screenshot": ("shot.png", PNG, "image/png")})
    assert ok.status_code == 201 and ok.json()["screenshot_file_id"]
    fake = send_feedback(
        client, files={"screenshot": ("shot.png", b"MZ\x90\x00 not an image", "image/png")}
    )
    assert fake.status_code in (415, 422)
    assert send_feedback(client, data={"text": "x"}).status_code == 400
    assert send_feedback(client, data={"kind": "complaint"}).status_code == 400
    assert db.scalar(select(func.count(Feedback.id))) == 1


def test_admin_triages_feedback_and_only_staff_with_settings_read_see_it(
    db, as_role, make_user, login
) -> None:
    reporter, _ = as_role("marketing")
    item = send_feedback(reporter, files={"screenshot": ("s.png", PNG, "image/png")}).json()
    reporter.post("/api/v1/auth/logout")
    assert reporter.get("/api/v1/feedback").status_code in (401, 403)

    admin = login(make_user("admin"))
    page = admin.get("/api/v1/feedback").json()
    assert page["total"] == 1 and page["counts"]["new"] == 1
    resp = admin.patch(
        f"/api/v1/feedback/{item['id']}", json={"status": "triaged", "admin_note": "Reproduced"}
    )
    assert resp.status_code == 200 and resp.json()["status"] == "triaged"
    assert admin.get("/api/v1/feedback", params={"status": "new"}).json()["total"] == 0
    assert admin.patch(f"/api/v1/feedback/{item['id']}", json={"status": "done"}).status_code == 422
    shot = admin.get(f"/api/v1/feedback/{item['id']}/screenshot")
    assert shot.status_code == 200 and shot.content == PNG
    assert shot.headers["x-content-type-options"] == "nosniff"
    admin.post("/api/v1/auth/logout")

    director = login(make_user("director"))  # reads, cannot change
    assert director.get("/api/v1/feedback").status_code == 200
    assert (
        director.patch(f"/api/v1/feedback/{item['id']}", json={"status": "fixed"}).status_code
        == 403
    )
    director.post("/api/v1/auth/logout")

    # The screenshot file itself is not open to every staff role through /files.
    marketing = login(make_user("marketing"))
    assert marketing.get(f"/api/v1/files/{item['screenshot_file_id']}").status_code == 403


# ------------------------------------------------------------------ ENG-04: usage report
def test_page_views_are_recorded_without_record_ids_and_not_twice(db, as_role) -> None:
    client, user = as_role("bd_executive")
    tender = make_tender(db)
    path = f"/tenders/{tender.id}?tab=docs"
    assert client.post("/api/v1/usage/views", json={"path": path}).status_code == 204
    client.post("/api/v1/usage/views", json={"path": path})  # reload within 30 seconds
    client.post("/api/v1/usage/views", json={"path": "/api/v1/users"})  # not an app page
    client.post("/api/v1/usage/views", json={"path": "/tenders/../../etc"})
    rows = db.scalars(select(PageView)).all()
    assert len(rows) == 1
    assert (rows[0].path, rows[0].entity_id, rows[0].user_id) == (
        "/tenders/:id",
        tender.id,
        user.id,
    )


def test_usage_report_counts_the_pilot_metrics(db, as_role, make_user, login) -> None:
    director = make_user("director", name="Director One")
    bd_client, bd = as_role("bd_executive")
    t1, t2 = make_tender(db, "Tender one"), make_tender(db, "Tender two")
    for t in (t1, t2, t1):
        bd_client.post("/api/v1/usage/views", json={"path": f"/tenders/{t.id}"})
    bd_client.post("/api/v1/usage/views", json={"path": "/inquiries"})
    # An AI field corrected by a person (corrected_fields changes) and a Go/No-Go decision.
    assert (
        bd_client.patch(f"/api/v1/tenders/{t1.id}", json={"reference_no": "REAL-7"}).status_code
        == 200
    )
    bd_client.post("/api/v1/auth/logout")
    dir_client = login(director)
    assert (
        dir_client.post(
            f"/api/v1/tenders/{t1.id}/go-no-go", json={"decision": "go", "reason": "Fit"}
        ).status_code
        == 200
    )
    dir_client.post("/api/v1/auth/logout")
    architect = make_user("architect", name="Architect One")
    arch_client = login(architect)
    inq = arch_client.post(
        "/api/v1/inquiries",
        json={
            "channel": "phone",
            "name": "Hina",
            "company": "Hina Traders",
            "message": "ERP",
            "phone": "+92 300 1112223",
        },
    )
    assert inq.status_code == 201, inq.text
    arch_client.post("/api/v1/auth/logout")
    admin_client = login(make_user("admin"))
    report = admin_client.get("/api/v1/reports/usage", params={"weeks": 2}).json()
    by_email = {u["email"]: u for u in report["users"]}
    mine = by_email[bd.email]["totals"]
    assert mine["tenders_reviewed"] == 2 and mine["screens"] == 2 and mine["active_days"] == 1
    assert mine["logins"] == 1  # the as_role login
    d = by_email[director.email]["totals"]
    assert d["decisions"] == 1 and d["logins"] == 1
    assert by_email[architect.email]["totals"]["inquiries_handled"] == 1
    assert len(report["weeks"]) == 2
    assert {s["path"] for s in report["screens"]} >= {"/tenders/:id", "/inquiries"}
    assert report["speed_to_lead"]["inquiries"] == 1


def test_usage_report_needs_settings_read(as_role) -> None:
    assert as_role("director")[0].get("/api/v1/reports/usage").status_code == 200
    assert as_role("marketing")[0].get("/api/v1/reports/usage").status_code == 403


def test_week_buckets_use_pakistan_time() -> None:
    from datetime import date

    assert usage_service.week_start(date(2026, 12, 15)) == date(2026, 12, 14)  # Tuesday -> Monday
    # Sunday 20:00 UTC is already Monday in Karachi, so it belongs to the next week.
    at = datetime(2026, 12, 20, 20, 0, tzinfo=UTC)
    assert usage_service.week_start(usage_service._pkt_day(at)) == date(2026, 12, 21)


# ------------------------------------------------------------------ ENG-05: speed to lead
def new_inquiry(db: Any, minutes_ago: int = 90) -> Inquiry:
    inquiry, _ = inquiry_service.create_inquiry(
        db,
        {
            "name": "Sara",
            "company": "Sara Textiles",
            "message": "Need ERP",
            "email": "s@sara.example",
        },
        channel="phone",
        raw={},
        user=None,
    )
    inquiry.received_at = utcnow() - timedelta(minutes=minutes_ago)
    db.commit()
    return inquiry


def test_first_contact_is_stored_once_and_shown(db, as_role) -> None:
    client, user = as_role("architect")
    inquiry = new_inquiry(db)
    resp = client.post(f"/api/v1/inquiries/{inquiry.id}/first-contact", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["first_contact_at"] and body["first_contact_by_name"] == user.name
    first = body["first_contact_at"]
    # Pressing again must not move the time: the figure cannot be improved afterwards.
    again = client.post(f"/api/v1/inquiries/{inquiry.id}/first-contact", json={}).json()
    assert again["first_contact_at"] == first
    listing = client.get("/api/v1/inquiries").json()["items"][0]
    assert listing["first_contact_at"] == first


def test_first_contact_time_rules(db, as_role) -> None:
    client, _ = as_role("architect")
    inquiry = new_inquiry(db, minutes_ago=60)
    url = f"/api/v1/inquiries/{inquiry.id}/first-contact"
    before = (inquiry.received_at - timedelta(minutes=5)).isoformat()
    assert client.post(url, json={"at": before}).status_code == 400
    future = (utcnow() + timedelta(hours=1)).isoformat()
    assert client.post(url, json={"at": future}).status_code == 400
    earlier = (inquiry.received_at + timedelta(minutes=12)).isoformat()
    assert client.post(url, json={"at": earlier}).status_code == 200


def test_speed_to_lead_summary(db, as_role) -> None:
    client, _ = as_role("admin")
    fast, slow, _open = (
        new_inquiry(db, 100),
        new_inquiry_n(db, 200, "b"),
        new_inquiry_n(db, 50, "c"),
    )
    for inquiry, minutes in ((fast, 20), (slow, 180)):
        client.post(
            f"/api/v1/inquiries/{inquiry.id}/first-contact",
            json={"at": (inquiry.received_at + timedelta(minutes=minutes)).isoformat()},
        )
    summary = client.get("/api/v1/reports/usage").json()["speed_to_lead"]
    assert summary == {"inquiries": 3, "contacted": 2, "median_minutes": 100.0, "within_hour": 1}


def new_inquiry_n(db: Any, minutes_ago: int, tag: str) -> Inquiry:
    inquiry, _ = inquiry_service.create_inquiry(
        db,
        {
            "name": f"Lead {tag}",
            "company": f"Company {tag}",
            "message": "Need ERP",
            "phone": f"+92 300 000000{len(tag)}{ord(tag[0])}",
        },
        channel="phone",
        raw={},
        user=None,
    )
    inquiry.received_at = utcnow() - timedelta(minutes=minutes_ago)
    db.commit()
    return inquiry


def test_viewer_roles_cannot_mark_first_contact(db, as_role) -> None:
    inquiry = new_inquiry(db)
    assert (
        as_role("marketing")[0]
        .post(f"/api/v1/inquiries/{inquiry.id}/first-contact", json={})
        .status_code
        == 403
    )


# ------------------------------------------------------------------ ENG-06: test alert
def test_test_alert_reports_each_channel(db, as_role, fake_channels) -> None:
    client, user = as_role("bd_executive")
    results = {r["channel"]: r for r in client.post("/api/v1/notifications/test-me").json()}
    assert results["in_app"]["ok"] and results["email"]["ok"]
    # No Telegram chat id saved yet: says so instead of failing silently.
    assert not results["telegram"]["ok"] and "chat id" in results["telegram"]["message"]
    assert fake_channels["email"] == [(user.email, "Test alert from Novu Deal Radar")]
    assert fake_channels["telegram"] == []
    client.patch("/api/v1/users/me/notification-prefs", json={"telegram_chat_id": "12345"})
    results = {r["channel"]: r for r in client.post("/api/v1/notifications/test-me").json()}
    assert results["telegram"]["ok"] and len(fake_channels["telegram"]) == 1


def test_test_alert_shows_a_channel_failure_in_the_answer(db, as_role, monkeypatch) -> None:
    class Broken:
        name = "email"

        def is_configured(self) -> bool:
            return True

        def send(self, user: Any, n: Any) -> None:
            raise channels.ChannelError("Login failed: the username or password is wrong.")

    monkeypatch.setattr(notification_service, "channel_registry", lambda: {"email": Broken()})
    client, _ = as_role("architect")
    email = next(
        r for r in client.post("/api/v1/notifications/test-me").json() if r["channel"] == "email"
    )
    assert not email["ok"] and "password is wrong" in email["message"]


def test_test_alert_says_when_the_server_is_not_set_up(db, as_role, monkeypatch) -> None:
    class Off:
        name = "email"

        def is_configured(self) -> bool:
            return False

    monkeypatch.setattr(notification_service, "channel_registry", lambda: {"email": Off()})
    client, _ = as_role("architect")
    email = next(
        r for r in client.post("/api/v1/notifications/test-me").json() if r["channel"] == "email"
    )
    assert not email["ok"] and "SMTP_HOST" in email["message"]


# ------------------------------------------------------------------ ENG-07: uptime check
@pytest.fixture
def uptime():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "infra"))
    try:
        import uptime_check

        yield uptime_check
    finally:
        sys.path.pop(0)
        sys.modules.pop("uptime_check", None)


def test_uptime_alerts_after_two_failures_only_once_and_on_recovery(uptime, tmp_path) -> None:
    mails: list[tuple[str, str]] = []
    answers = iter(
        [(True, "HTTP 200"), (False, "HTTP 503"), (False, "HTTP 503"), (False, "HTTP 503")]
    )
    answers2 = iter([(True, "HTTP 200"), (True, "HTTP 200")])
    state = tmp_path / "state.json"
    env = {"SMTP_HOST": "mail.test", "ADMIN_EMAIL": "admin@novulabs.net"}

    def mail(e: dict[str, str], subject: str, body: str) -> None:
        mails.append((e["ADMIN_EMAIL"], subject))

    def run(source: Any) -> str:
        return uptime.run("http://x/health", state, env, check=lambda url: next(source), mail=mail)

    run(answers)  # healthy
    run(answers)  # first failure: no mail yet
    assert mails == []
    assert "mailed down" in run(answers)  # second in a row
    run(answers)  # still down: no second mail
    assert len(mails) == 1 and mails[0][1].startswith("[Novu Deal Radar] DOWN")
    assert "mailed recovered" in run(answers2)
    run(answers2)
    assert [s.split(":")[0] for _, s in mails] == [
        "[Novu Deal Radar] DOWN",
        "[Novu Deal Radar] Recovered",
    ]


def test_uptime_single_blip_sends_nothing(uptime, tmp_path) -> None:
    results = [(False, "no answer"), (True, "HTTP 200"), (False, "no answer"), (True, "HTTP 200")]
    state = tmp_path / "state.json"
    mails: list[str] = []
    for ok in results:
        uptime.run(
            "http://x/health",
            state,
            {},
            check=lambda url, r=ok: r,
            mail=lambda *a: mails.append("x"),
        )
    assert mails == []


def test_uptime_keeps_alerting_if_the_mail_could_not_be_sent(uptime, tmp_path) -> None:
    state = tmp_path / "state.json"

    def broken(*a: Any) -> None:
        raise RuntimeError("SMTP down too")

    for _ in range(2):
        with contextlib.suppress(RuntimeError):
            uptime.run("http://x/health", state, {}, check=lambda u: (False, "x"), mail=broken)
    sent: list[str] = []
    uptime.run(
        "http://x/health", state, {}, check=lambda u: (False, "x"), mail=lambda *a: sent.append("y")
    )
    assert sent == ["y"]  # the state was not saved as "alerted", so the next run tries again


def test_uptime_reads_env_file_and_probe_treats_errors_as_down(
    uptime, tmp_path, monkeypatch
) -> None:
    monkeypatch.delenv("SMTP_HOST", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# c\nSMTP_HOST=mail.test\nADMIN_EMAIL='a@b.example'\nAPP_BASE_URL=https://r.test/\n"
    )
    env = uptime.load_env(env_file)
    assert env["ADMIN_EMAIL"] == "a@b.example" and env["SMTP_HOST"] == "mail.test"
    ok, detail = uptime.probe("http://127.0.0.1:1/health", timeout=0.5)
    assert not ok and "no answer" in detail


# ------------------------------------------------------------------ ENG-08: data safety
def statuses(checks: list[Any]) -> dict[str, str]:
    return {c.name: c.status for c in checks}


def test_safety_check_flags_a_development_setup(db, make_user) -> None:
    from app.core.security import hash_password

    weak = make_user("admin", email="weak@novulabs.net")
    weak.password_hash = hash_password("Admin-Local-12345")
    db.commit()
    checks = safety_check.run_checks(db)
    result = statuses(checks)
    assert result["No active user has a default password"] == "fail"
    assert result["APP_ENV is production"] == "fail"  # tests run with APP_ENV=test
    assert result["Names, e-mails, phones, CNIC and amounts are hidden before an AI call"] == "pass"
    route = next(c for c in checks if c.area == "Routes")
    assert route.status == "pass", route.detail
    report = safety_check.render(checks, environment="test")
    assert "NOT READY" in report and "weak@novulabs.net" in report
    assert "s3cret" not in report


def test_safety_check_passes_a_clean_production_setup(db, make_user, monkeypatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "app_env", "production")
    monkeypatch.setattr(s, "cookie_secure", True)
    monkeypatch.setattr(s, "outreach_sending_enabled", False)
    monkeypatch.setattr(s, "app_secret_key", "x" * 48)
    monkeypatch.setattr(s, "database_url", "postgresql+psycopg://novu:a-long-random-pass@db/novu")
    monkeypatch.setattr(s, "inquiry_webhook_secret", "hook-secret")
    admin = make_user("admin")
    admin.totp_enabled = True
    db.commit()
    checks = safety_check.run_checks(db, s)
    failing = [c for c in checks if c.status == "fail"]
    assert not failing, [(c.name, c.detail) for c in failing]


def test_safety_check_finds_ai_results_stored_for_confidential_accounts(db) -> None:
    from app.models.core import AIResult

    account = account_service.find_or_create(db, "Secret Bank", type_slug="bank")
    account.confidential = True
    db.flush()
    db.add(
        AIResult(
            task_id="next_best_action",
            prompt_version="1",
            status="ok",
            entity_type="account",
            entity_id=account.id,
            input_hash="h",
        )
    )
    db.commit()
    result = statuses(safety_check.data_checks(db))
    assert result["No AI answer was stored for a confidential account"] == "fail"
    assert result["Confidential accounts and opportunities"] == "pass"


def test_audit_log_does_not_record_page_views(db, as_role) -> None:
    client, _ = as_role("bd_executive")
    client.post("/api/v1/usage/views", json={"path": "/tenders"})
    assert (
        db.scalar(select(func.count(AuditLog.id)).where(AuditLog.entity_type == "page_views")) == 0
    )
    assert db.scalar(select(func.count(Mailbox.id))) == 0
