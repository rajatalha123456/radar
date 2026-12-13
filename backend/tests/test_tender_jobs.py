"""Scheduled Tender Radar work: deadline reminders (TR-10), daily digest (TR-06), AI re-queue,
source registry API (TR-01, TR-14) and the beat schedule per source (TR-02)."""

from datetime import datetime, time, timedelta

import pytest
from sqlalchemy import select

from app.adapters.tenders.common import PKT
from app.core.db import utcnow
from app.models.core import JobRun, Notification, Source
from app.models.tenders import Tender, TenderEvent
from app.services import job_service, tender_service


def make_tender(db, title: str, **fields) -> Tender:
    tender = tender_service.create_tender(
        db,
        fields={"title": title, **fields},
        raw_text=title,
        source_id=None,
        origin="test",
        hash_value=tender_service.dedupe_hash(
            source_key="jobs", external_ref=title, title=None, agency=None, closing_at=None
        ),
    )
    db.commit()
    return tender


def closing_in(days: int) -> datetime:
    today = datetime.now(PKT).date()
    return datetime.combine(today + timedelta(days=days), time(11, 0), tzinfo=PKT)


def test_deadline_reminders_7_3_1_0_days_idempotent(db, make_user, fake_channels) -> None:
    owner = make_user("bd_executive")
    coordinator = make_user("bid_coordinator")
    tracked = {}
    for days in (7, 3, 1, 0, 5):
        t = make_tender(db, f"Tender closing in {days}", closing_at=closing_in(days))
        t.stage, t.owner_id = "preparing", owner.id
        tracked[days] = t
    untracked = make_tender(db, "New tender", closing_at=closing_in(3))  # stage new
    db.commit()

    found, sent = tender_service.send_deadline_reminders(db)
    assert found == 5
    titles = [
        n.title
        for n in db.scalars(
            select(Notification).where(
                Notification.user_id == owner.id, Notification.channel == "in_app"
            )
        )
    ]
    assert sorted(titles) == sorted(
        [
            "Tender closes in 7 days: Tender closing in 7",
            "Tender closes in 3 days: Tender closing in 3",
            "Tender closes in 1 day: Tender closing in 1",
            "Tender closes today: Tender closing in 0",
        ]
    )
    coord = db.scalars(select(Notification).where(Notification.user_id == coordinator.id)).all()
    assert len([n for n in coord if n.channel == "in_app"]) == 4
    assert all(untracked.title not in n.title for n in coord)
    # Never sent twice (NFR-07).
    assert tender_service.send_deadline_reminders(db)[1] == 0
    reminders = db.scalars(select(TenderEvent).where(TenderEvent.type == "reminder")).all()
    assert len(reminders) == 4
    assert any(t.startswith("Tender closes") for _, t in fake_channels["telegram"])


def test_daily_digest_lists_new_tenders_above_40(db, make_user, fake_channels) -> None:
    director = make_user("director")
    marketing = make_user("marketing")
    for title, score in (("AML system", 82), ("Portal", 41), ("Hardware", 40), ("Old", 90)):
        t = make_tender(db, title)
        t.score = score
    old = db.scalar(select(Tender).where(Tender.title == "Old"))
    old.created_at = utcnow() - timedelta(days=3)
    db.commit()

    found, sent = tender_service.send_daily_digest(db)
    assert found == 2
    digest = db.scalar(
        select(Notification).where(
            Notification.user_id == director.id, Notification.type == "tender_digest"
        )
    )
    assert digest.body.splitlines()[0].startswith("[82] AML system")
    assert "Hardware" not in digest.body and "Old" not in digest.body
    assert db.scalar(select(Notification).where(Notification.user_id == marketing.id)) is None
    assert tender_service.send_daily_digest(db)[1] == 0  # one digest per day


def test_digest_with_nothing_new_sends_nothing(db, make_user) -> None:
    make_user("director")
    assert tender_service.send_daily_digest(db) == (0, 0)


def test_requeue_job_retries_tenders_waiting_for_ai(db, monkeypatch) -> None:
    queued: list = []
    monkeypatch.setattr(tender_service, "enqueue_ai", queued.append)
    waiting = make_tender(db, "Waiting")
    waiting.ai_status = "waiting_quota"
    done = make_tender(db, "Done")
    done.ai_status = "done"
    db.commit()
    assert job_service.requeue_tender_ai(db) == (1, 1)
    assert queued == [waiting.id]


def test_tender_jobs_appear_in_job_monitor(as_role) -> None:
    client, _ = as_role("admin")
    jobs = {j["name"]: j for j in client.get("/api/v1/jobs").json()}
    assert jobs["tender_digest"]["schedule"] == "0 9 * * *"
    assert jobs["tender_crawl"]["schedule"] == "per source"
    assert jobs["tender_deadline_reminders"]["schedule"] == "0 */2 * * *"


def test_beat_schedule_has_one_crawl_per_enabled_source(db) -> None:
    from app.workers.celery_app import build_beat_schedule

    db.add_all(
        [
            Source(
                module="tender",
                name="A",
                adapter_key="ppra_epms",
                base_url="https://a.test",
                schedule_cron="0 6,14 * * *",
            ),
            Source(
                module="tender",
                name="B",
                adapter_key="kppra",
                base_url="https://b.test",
                enabled=False,
            ),
        ]
    )
    db.commit()
    schedule = build_beat_schedule()
    assert "tender_crawl:ppra_epms:0" in schedule
    assert not any(k.startswith("tender_crawl:kppra") for k in schedule)
    entry = schedule["tender_crawl:ppra_epms:0"]
    assert entry["args"][0] == "tender_crawl" and "source_id" in entry["args"][2]
    assert "tender_digest" in schedule and "tender_deadline_reminders" in schedule


# ------------------------------------------------------------------ sources API
@pytest.mark.parametrize(
    ("role", "read", "write"),
    [
        ("admin", 200, 201),
        ("director", 200, 403),
        ("architect", 403, 403),
        ("bd_executive", 403, 403),
        ("marketing", 403, 403),
    ],
)
def test_sources_permissions(as_role, role, read, write) -> None:
    client, _ = as_role(role)
    assert client.get("/api/v1/sources").status_code == read
    resp = client.post(
        "/api/v1/sources",
        json={
            "name": "Federal PPRA",
            "adapter_key": "ppra_epms",
            "base_url": "https://epms.ppra.gov.pk",
        },
    )
    assert resp.status_code == write


def test_source_registry_validation_and_run_now(as_role, db, monkeypatch) -> None:
    client, _ = as_role("admin")
    adapters = {a["key"] for a in client.get("/api/v1/sources/adapters").json()}
    assert {"ppra_epms", "kppra", "generic_table"} <= adapters

    bad = client.post(
        "/api/v1/sources",
        json={"name": "Xy", "adapter_key": "nope", "base_url": "https://x.test"},
    )
    assert bad.json()["error"]["code"] == "unknown_adapter"
    slow = client.post(
        "/api/v1/sources",
        json={
            "name": "Xy",
            "adapter_key": "ppra_epms",
            "base_url": "https://x.test",
            "rate_limit_seconds": 1,
        },
    )
    assert slow.status_code == 422
    generic = client.post(
        "/api/v1/sources",
        json={"name": "Sindh", "adapter_key": "generic_table", "base_url": "https://s.test"},
    )
    assert generic.json()["error"]["code"] == "validation_error"  # needs selectors

    created = client.post(
        "/api/v1/sources",
        json={
            "name": "Federal PPRA",
            "adapter_key": "ppra_epms",
            "base_url": "https://epms.ppra.gov.pk/",
            "schedule_cron": "0 6,14 * * *",
        },
    ).json()
    assert created["base_url"] == "https://epms.ppra.gov.pk" and created["health"] == "never"
    dup = client.post(
        "/api/v1/sources",
        json={"name": "Again", "adapter_key": "ppra_epms", "base_url": "https://e.test"},
    )
    assert dup.status_code == 409

    patched = client.patch(f"/api/v1/sources/{created['id']}", json={"schedule_cron": "bad"})
    assert patched.json()["error"]["code"] == "validation_error"

    ran: list = []
    monkeypatch.setattr(
        "app.services.crawl_service.crawl_source",
        lambda db, s, run=None: ran.append(s.id) or (0, 0),
    )
    run = client.post(f"/api/v1/sources/{created['id']}/run")
    assert run.status_code == 202 and run.json()["source_id"] == created["id"]
    assert ran and db.get(JobRun, run.json()["id"]).status == "success"

    client.patch(f"/api/v1/sources/{created['id']}", json={"enabled": False})
    assert client.post(f"/api/v1/sources/{created['id']}/run").json()["error"]["code"] == (
        "source_disabled"
    )


def test_two_generic_sources_get_distinct_keys(as_role) -> None:
    client, _ = as_role("admin")
    cfg = {"row_selector": "tr", "fields": {"external_ref": "td"}}
    keys = [
        client.post(
            "/api/v1/sources",
            json={
                "name": n,
                "adapter_key": "generic_table",
                "base_url": "https://g.test",
                "config": cfg,
            },
        ).json()["adapter_key"]
        for n in ("One", "Two")
    ]
    assert keys == ["generic_table", "generic_table:2"]
