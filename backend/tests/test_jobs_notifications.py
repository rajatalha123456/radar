"""Job monitor (CORE-06), scheduled sample job (KB-04) and notifications (CORE-04)."""

import json
import smtplib
from datetime import date, timedelta

import httpx
import pytest
import respx
from sqlalchemy import select

from app.core.config import get_settings
from app.models.core import JobRun, Notification
from app.models.kb import KBItem
from app.notifications.channels import (
    ChannelError,
    EmailChannel,
    SlackChannel,
    TelegramChannel,
    WhatsAppChannel,
)
from app.services import job_service, notification_service
from app.workers.celery_app import build_beat_schedule


def add_expiring_doc(db, days: int = 10) -> KBItem:
    item = KBItem(
        type="company_doc",
        title="NTN certificate",
        body="",
        expiry_date=date.today() + timedelta(days=days),
        embedding_status="ok",
    )
    db.add(item)
    db.commit()
    return item


def test_beat_schedule_contains_sample_job() -> None:
    schedule = build_beat_schedule()
    entry = schedule["kb_doc_expiry_check"]
    assert entry["task"] == "app.workers.tasks.run_job"
    assert entry["args"] == ["kb_doc_expiry_check", None]
    assert str(entry["schedule"].hour) == "{8}" and str(entry["schedule"].minute) == "{0}"


def test_job_monitor_run_now_and_history(as_role, client, db, make_user, fake_channels) -> None:
    coordinator = make_user("bid_coordinator")
    add_expiring_doc(db)
    as_role("admin")

    jobs = {j["name"]: j for j in client.get("/api/v1/jobs").json()}
    assert jobs["kb_doc_expiry_check"]["schedule"] == "0 8 * * *"
    assert jobs["kb_doc_expiry_check"]["last_run"] is None

    run = client.post("/api/v1/jobs/run", json={"job_name": "kb_doc_expiry_check"})
    assert run.status_code == 202
    runs = client.get("/api/v1/jobs/runs", params={"job_name": "kb_doc_expiry_check"}).json()
    first = runs["items"][0]
    assert first["status"] == "success" and first["trigger"] == "manual"
    assert first["items_found"] == 1 and first["duration_ms"] is not None
    assert [e for e, _ in fake_channels["email"]] == [coordinator.email]

    last = {j["name"]: j for j in client.get("/api/v1/jobs").json()}["kb_doc_expiry_check"]
    assert last["last_run"]["id"] == first["id"]


def test_expiry_alert_is_idempotent(db, make_user, fake_channels) -> None:
    make_user("bid_coordinator")
    add_expiring_doc(db)
    job_service.execute(db, "kb_doc_expiry_check", None)
    job_service.execute(db, "kb_doc_expiry_check", None)
    assert len(fake_channels["email"]) == 1
    assert db.scalar(select(Notification).where(Notification.channel == "in_app")) is not None


def test_documents_far_from_expiry_not_alerted(db, make_user, fake_channels) -> None:
    make_user("bid_coordinator")
    add_expiring_doc(db, days=60)
    run = job_service.execute(db, "kb_doc_expiry_check", None)
    assert run.items_found == 0 and fake_channels["email"] == []


def test_failed_job_alerts_admin_and_can_be_retried(
    as_role, client, db, monkeypatch, fake_channels
) -> None:
    _, admin = as_role("admin")
    boom = {"fail": True}

    def body(_db, _run):
        if boom["fail"]:
            raise RuntimeError("source unreachable")
        return 3, 2

    monkeypatch.setitem(job_service.JOB_BODIES, "kb_doc_expiry_check", body)
    client.post("/api/v1/jobs/run", json={"job_name": "kb_doc_expiry_check"})
    failed = db.scalar(select(JobRun).where(JobRun.status == "failed"))
    assert "source unreachable" in failed.error
    assert [e for e, _ in fake_channels["email"]] == [admin.email]

    boom["fail"] = False
    retry = client.post(f"/api/v1/jobs/{failed.id}/retry")
    assert retry.status_code == 202
    db.expire_all()
    new = db.get(JobRun, retry.json()["id"])
    assert (new.status, new.trigger, new.retry_of_id, new.items_new) == (
        "success",
        "retry",
        failed.id,
        2,
    )


def test_unknown_job_404(as_role, client) -> None:
    as_role("admin")
    assert client.post("/api/v1/jobs/run", json={"job_name": "nope"}).status_code == 404


@pytest.mark.parametrize(
    ("role", "read", "write"),
    [
        ("admin", 200, 202),
        ("director", 200, 403),
        ("architect", 403, 403),
        ("bd_executive", 403, 403),
        ("bid_coordinator", 403, 403),
        ("marketing", 403, 403),
    ],
)
def test_job_monitor_permissions(as_role, client, role, read, write) -> None:
    as_role(role)
    assert client.get("/api/v1/jobs").status_code == read
    assert (
        client.post("/api/v1/jobs/run", json={"job_name": "kb_reembed_pending"}).status_code
        == write
    )


# ------------------------------------------------------------------ notifications
def test_test_notification_reaches_user_on_telegram_and_email(
    as_role, client, make_user, fake_channels
) -> None:
    target = make_user("architect", notification_prefs={"telegram_chat_id": "777"})
    as_role("admin")
    resp = client.post(
        "/api/v1/notifications/test",
        json={"user_id": str(target.id), "channels": ["in_app", "email", "telegram"]},
    )
    assert resp.status_code == 201
    assert {n["channel"]: n["status"] for n in resp.json()} == {
        "in_app": "sent",
        "email": "sent",
        "telegram": "sent",
    }
    assert fake_channels["email"] == [(target.email, "Test notification from Novu Deal Radar")]
    assert len(fake_channels["telegram"]) == 1


def test_in_app_notifications_list_and_read(as_role, client, db) -> None:
    _, user = as_role("marketing")
    notification_service.notify(db, user, event_type="test", title="Hello", channels=["in_app"])
    assert client.get("/api/v1/notifications/unread-count").json() == {"count": 1}
    items = client.get("/api/v1/notifications").json()["items"]
    assert client.post(f"/api/v1/notifications/{items[0]['id']}/read").status_code == 200
    assert client.get("/api/v1/notifications/unread-count").json() == {"count": 0}


def test_user_channel_preferences_respected(db, make_user, fake_channels) -> None:
    user = make_user(notification_prefs={"events": {"kb_doc_expiry": ["in_app", "telegram"]}})
    created = notification_service.notify(db, user, event_type="kb_doc_expiry", title="x")
    assert sorted(n.channel for n in created) == ["in_app", "telegram"]


def test_disabled_channel_skipped(db, make_user) -> None:
    from app.services import settings_service

    settings_service.update(db, {"notification_channels": {"email": False}})
    user = make_user()
    created = notification_service.notify(db, user, event_type="kb_doc_expiry", title="x")
    assert [n.channel for n in created] == ["in_app"]


def test_whatsapp_off_by_default(db, make_user) -> None:
    user = make_user(notification_prefs={"events": {"test": ["whatsapp"]}})
    assert notification_service.notify(db, user, event_type="test", title="x") == []
    with pytest.raises(ChannelError):
        WhatsAppChannel().send(user, Notification(title="x", body=""))


@respx.mock
def test_telegram_channel_calls_bot_api(make_user) -> None:
    route = respx.post("https://api.telegram.org/bot123:TEST/sendMessage").mock(
        return_value=httpx.Response(200, json={"ok": True})
    )
    user = make_user(notification_prefs={"telegram_chat_id": "555"})
    TelegramChannel().send(
        user, Notification(title="Tender alert", body="Score 82", link="/tenders/1")
    )
    payload = json.loads(route.calls[0].request.content)
    assert payload["chat_id"] == "555" and "Tender alert" in payload["text"]
    assert "/tenders/1" in payload["text"]


def test_telegram_requires_chat_id(make_user) -> None:
    with pytest.raises(ChannelError, match="telegram_chat_id"):
        TelegramChannel().send(make_user(), Notification(title="x", body=""))


@respx.mock
def test_slack_channel_posts_webhook(make_user) -> None:
    route = respx.post("https://hooks.slack.test/services/T/B/X").mock(
        return_value=httpx.Response(200, text="ok")
    )
    SlackChannel().send(make_user(name="Hina"), Notification(title="Digest", body=""))
    assert "@Hina" in json.loads(route.calls[0].request.content)["text"]


def test_email_channel_uses_smtp(make_user, monkeypatch) -> None:
    sent: list = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert host == "smtp.test.local" and port == 587

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **kw):
            sent.append("tls")

        def login(self, *a):
            sent.append("login")

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    user = make_user(email="hina@novulabs.net")
    EmailChannel().send(user, Notification(title="Hello", body="Body"))
    msg = sent[-1]
    assert sent[0] == "tls" and msg["To"] == "hina@novulabs.net"
    assert msg["Subject"] == "[Novu Deal Radar] Hello"


def test_failed_delivery_recorded(db, make_user, monkeypatch) -> None:
    class Broken:
        name = "email"

        def is_configured(self):
            return True

        def send(self, user, n):
            raise ChannelError("SMTP down")

    monkeypatch.setattr(notification_service, "channel_registry", lambda: {"email": Broken()})
    user = make_user()
    n = notification_service.notify(db, user, event_type="test", title="x", channels=["email"])[0]
    db.refresh(n)
    assert n.status == "failed" and n.error == "SMTP down"


def test_unconfigured_channels_are_not_queued(db, make_user, monkeypatch) -> None:
    """Found by the end-to-end tests: without SMTP_HOST or a bot token, email and Telegram
    notifications were created, then failed and retried, keeping the worker busy."""
    queued: list[object] = []
    monkeypatch.setattr(notification_service, "enqueue", queued.append)
    monkeypatch.setattr(
        notification_service,
        "channel_registry",
        lambda: {"email": EmailChannel(), "telegram": TelegramChannel()},
    )
    monkeypatch.setattr(get_settings(), "smtp_host", None)
    monkeypatch.setattr(get_settings(), "telegram_bot_token", None)
    user = make_user("director", notification_prefs={"telegram_chat_id": "42"})
    created = notification_service.notify(db, user, event_type="tender_alert", title="Alert")
    assert [n.channel for n in created] == ["in_app"]
    assert queued == []
