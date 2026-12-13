"""Tender AI quality report: extraction accuracy from saved corrections and alert latency."""

from datetime import timedelta

import pytest

from app.core.db import utcnow
from app.models.core import AIResult, Notification
from app.services import report_service, tender_service
from tests.test_tenders_api import make_tender


def extracted(db, title: str, ai_fields: list[str], **fields):  # type: ignore[no-untyped-def]
    tender = make_tender(db, title=title, **fields)
    tender.ai_fields = ai_fields
    db.add(
        AIResult(
            task_id="tender_extract",
            prompt_version="1",
            status="ok",
            entity_type="tender",
            entity_id=tender.id,
            input_hash=title,
            output={},
            valid=True,
        )
    )
    db.commit()
    return tender


def test_accuracy_per_field_from_corrections(db, make_user) -> None:
    user = make_user("architect")
    a = extracted(db, "ERP system A", ["category", "method", "reference_no"], category="ERP")
    b = extracted(db, "ERP system B", ["category", "method"], category="ERP", method="Open")
    extracted(db, "ERP system C", ["category"], category="Software")
    make_tender(db, title="Never extracted")  # no tender_extract result: not counted

    tender_service.update_fields(db, a, {"category": "Software development"}, user)
    tender_service.update_fields(db, b, {"method": "Single stage two envelope"}, user)
    tender_service.update_fields(db, b, {"title": "ERP system B (renamed)"}, user)  # not AI

    report = report_service.extraction_accuracy(db, limit=50)
    assert report["tenders"] == 3
    assert report["reviewed"] == 2  # a and b have corrections
    fields = {f["field"]: f for f in report["fields"]}
    assert fields["category"]["filled"] == 3 and fields["category"]["corrected"] == 1
    assert fields["category"]["accuracy"] == pytest.approx(2 / 3, abs=1e-4)
    assert fields["category"]["accuracy_reviewed"] == 0.5
    assert fields["method"] == {
        "field": "method",
        "filled": 2,
        "corrected": 1,
        "accuracy": 0.5,
        "filled_reviewed": 2,
        "corrected_reviewed": 1,
        "accuracy_reviewed": 0.5,
    }
    assert fields["reference_no"]["accuracy"] == 1.0
    assert "title" not in fields
    assert report["overall"]["filled"] == 6 and report["overall"]["corrected"] == 2
    corrections = {
        (c["field"], c["ai_value"], c["corrected_value"]) for c in report["recent_corrections"]
    }
    assert ("category", "ERP", "Software development") in corrections
    assert ("method", "Open", "Single stage two envelope") in corrections


def test_accuracy_uses_only_the_latest_tenders(db) -> None:
    for n in range(4):
        extracted(db, f"ERP tender {n}", ["category"])
    assert report_service.extraction_accuracy(db, limit=2)["tenders"] == 2


def test_alert_latency_excludes_samples_and_uses_first_sent(db, make_user) -> None:
    user = make_user("director")
    now = utcnow()
    fast = make_tender(db, title="Core banking", published_at=now - timedelta(hours=3))
    fast.created_at = now - timedelta(minutes=40)
    fast.alerted_at = now - timedelta(minutes=30)
    slow = make_tender(db, title="HRMS")
    slow.created_at = now - timedelta(hours=5)
    slow.alerted_at = now - timedelta(hours=2)
    sample = make_tender(db, title="[SAMPLE] x")
    sample.origin = "sample"
    sample.alerted_at = now
    db.add(
        Notification(
            user_id=user.id,
            type="tender_alert",
            title="t",
            link=f"/tenders/{fast.id}",
            channel="email",
            status="sent",
            sent_at=now - timedelta(minutes=25),
        )
    )
    db.commit()

    report = report_service.alert_latency(db)
    assert report["count"] == 2
    items = {i["title"]: i for i in report["items"]}
    assert "[SAMPLE] x" not in items
    assert items["Core banking"]["crawl_to_alert_seconds"] == 15 * 60  # first send, not alerted_at
    assert items["Core banking"]["published_to_alert_seconds"] == 155 * 60
    assert items["HRMS"]["crawl_to_alert_seconds"] == 3 * 3600
    assert items["HRMS"]["published_to_alert_seconds"] is None
    assert report["within_target"] == 1
    assert report["crawl_to_alert"]["max"] == 3 * 3600


@pytest.mark.parametrize(
    ("role", "status"), [("admin", 200), ("director", 200), ("architect", 403)]
)
def test_report_api_permissions(as_role, db, role, status) -> None:
    extracted(db, "ERP portal", ["category"], category="ERP")
    client, _ = as_role(role)
    resp = client.get("/api/v1/reports/tender-quality?limit=10")
    assert resp.status_code == status
    if status == 200:
        data = resp.json()
        assert data["extraction"]["tenders"] == 1
        assert data["alerts"]["target_seconds"] == 3600
