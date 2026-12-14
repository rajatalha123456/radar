"""Celery task wrappers (retries, re-queue on quota) and the AI admin API."""

import json
import uuid
from datetime import UTC, datetime

import pytest
from celery.exceptions import Retry
from sqlalchemy import select

from app.ai.llm_service import QuotaExhausted, QuotaWait
from app.models.core import JobRun, Notification
from app.services import job_service, kb_service
from app.workers import tasks
from app.workers.celery_app import celery_app

VALID = {"is_it_related": True, "reason": "Software system requested.", "confidence": 0.8}
INPUTS = {"title": "ERP for hospital", "agency": "Health Dept", "text": "Develop an ERP."}


@pytest.fixture(autouse=True)
def eager():
    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    yield
    celery_app.conf.task_always_eager = False


def test_scheduled_run_job_creates_and_completes_run(db) -> None:
    run_id = tasks.run_job.apply(args=["kb_doc_expiry_check", None]).get()
    run = db.get(JobRun, uuid.UUID(run_id))
    assert (run.status, run.trigger) == ("success", "schedule")


def test_run_job_retries_then_fails_and_alerts(db, make_user, monkeypatch, fake_channels) -> None:
    admin = make_user("admin")
    monkeypatch.setitem(
        job_service.JOB_BODIES,
        "kb_doc_expiry_check",
        lambda _db, _run: (_ for _ in ()).throw(RuntimeError("down")),
    )
    with pytest.raises(Retry):
        tasks.run_job.apply(args=["kb_doc_expiry_check", None], retries=0).get()
    run = db.scalar(select(JobRun))
    assert run.status == "retrying"

    with pytest.raises(RuntimeError):
        tasks.run_job.apply(args=["kb_doc_expiry_check", str(run.id)], retries=3).get()
    db.refresh(run)
    assert run.status == "failed"
    assert fake_channels["email"] == [(admin.email, "Job failed: kb_doc_expiry_check")]


def test_embed_task_requeues_on_quota(monkeypatch) -> None:
    calls: list[dict] = []

    def fake_retry(**kwargs):
        calls.append(kwargs)
        return Retry()

    monkeypatch.setattr(tasks.embed_kb_item, "retry", fake_retry)
    reset = datetime(2027, 1, 1, 8, 5, tzinfo=UTC)

    monkeypatch.setattr(kb_service, "embed_item", lambda *_: (_ for _ in ()).throw(QuotaWait(42)))
    with pytest.raises(Retry):
        tasks.embed_kb_item.apply(args=[str(uuid.uuid4())]).get()
    monkeypatch.setattr(
        kb_service, "embed_item", lambda *_: (_ for _ in ()).throw(QuotaExhausted(reset))
    )
    with pytest.raises(Retry):
        tasks.embed_kb_item.apply(args=[str(uuid.uuid4())]).get()
    assert calls[0]["countdown"] == 42 and calls[1]["eta"] == reset


def test_deliver_notification_task(db, make_user, fake_channels) -> None:
    user = make_user()
    n = Notification(user_id=user.id, type="test", title="Hi", body="", channel="email")
    db.add(n)
    db.commit()
    assert tasks.deliver_notification.apply(args=[str(n.id)]).get() == "sent"
    assert tasks.ping.apply().get()


def test_ai_admin_run_usage_and_limits(as_role, client, fake_providers) -> None:
    as_role("admin")
    fake_providers["gemini"].responses = [json.dumps(VALID)]
    run = client.post("/api/v1/ai/run", json={"task_id": "tender_filter", "inputs": INPUTS})
    assert run.status_code == 200, run.text
    assert run.json()["status"] == "ok" and run.json()["provider"] == "gemini"

    usage = client.get("/api/v1/ai/usage").json()
    assert usage[0]["provider"] == "gemini" and usage[0]["requests"] == 1
    limits = {(r["provider"], r["model"]): r for r in client.get("/api/v1/ai/limits").json()}
    flash = limits[("gemini", "gemini-3.5-flash-lite")]
    assert flash["used_today"] == 1 and flash["enforced"]["rpd"] == int(
        flash["limits"]["rpd"] * 0.8
    )
    assert client.get("/api/v1/ai/tasks").json() == sorted(
        [
            "account_brief",
            "call_notes",
            "content_draft",
            "next_best_action",
            "outreach_personalize",
            "proposal_draft",
            "reg_summarize",
            "reply_classify",
            "signal_score",
            "tender_extract",
            "tender_filter",
            "tender_go_no_go",
            "tender_score",
        ]
    )


def test_ai_admin_errors(as_role, client, fake_providers) -> None:
    as_role("admin")
    assert client.post("/api/v1/ai/run", json={"task_id": "nope", "inputs": {}}).status_code == 400
    missing = client.post("/api/v1/ai/run", json={"task_id": "tender_filter", "inputs": {}})
    assert missing.status_code == 400 and missing.json()["error"]["code"] == "validation_error"
    for p in fake_providers.values():
        p.is_configured = lambda: False  # type: ignore[method-assign]
    assert (
        client.post(
            "/api/v1/ai/run", json={"task_id": "tender_filter", "inputs": INPUTS}
        ).status_code
        == 503
    )


@pytest.mark.parametrize(
    ("role", "read", "write"),
    [
        ("admin", 200, 200),
        ("director", 200, 403),
        ("architect", 403, 403),
        ("bd_executive", 403, 403),
        ("bid_coordinator", 403, 403),
        ("marketing", 403, 403),
    ],
)
def test_ai_admin_permissions(as_role, client, fake_providers, role, read, write) -> None:
    as_role(role)
    fake_providers["gemini"].responses = [json.dumps(VALID)]
    assert client.get("/api/v1/ai/usage").status_code == read
    assert (
        client.post(
            "/api/v1/ai/run", json={"task_id": "tender_filter", "inputs": INPUTS}
        ).status_code
        == write
    )
