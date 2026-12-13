"""Analytics (AN-01), the Monday digest (AN-02) and CSV export (AN-03)."""

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.models.accounts import Account, Opportunity, ProductLead, Signal
from app.models.assist import Proposal
from app.models.core import AuditLog, Notification
from app.models.outreach import OutreachMessage
from app.models.regulatory import RegulatoryItem
from app.models.tenders import Tender
from app.services import analytics_service, export_service, job_service
from app.services.tender_service import PKT

# Monday 14 Dec 2026, 09:00 Pakistan time: "last week" is Mon 7 - Sun 13 Dec.
NOW = datetime(2026, 12, 14, 9, 0, tzinfo=PKT)
IN_WEEK = datetime(2026, 12, 9, 12, 0, tzinfo=PKT)
BEFORE = datetime(2026, 11, 1, 12, 0, tzinfo=PKT)
PERIOD = {"start": "2026-12-07", "end": "2026-12-13"}


def tender(db, *, title: str = "ERP system", created: datetime = IN_WEEK, **kw: Any) -> Tender:  # type: ignore[no-untyped-def]
    t = Tender(
        title=title,
        dedupe_hash=uuid.uuid4().hex,
        agency_name=kw.pop("agency_name", "Punjab IT Board"),
        created_at=created,
        origin=kw.pop("origin", "test"),
        **kw,
    )
    db.add(t)
    db.commit()
    return t


def account(db, name: str = "Bank Alfalah") -> Account:  # type: ignore[no-untyped-def]
    a = Account(name=name, normalized_name=name.lower() + uuid.uuid4().hex[:6])
    db.add(a)
    db.commit()
    return a


def opportunity(db, acc: Account, **kw: Any) -> Opportunity:  # type: ignore[no-untyped-def]
    o = Opportunity(account_id=acc.id, title=kw.pop("title", "Core banking app"), **kw)
    db.add(o)
    db.commit()
    return o


def reg_item(db, score: int | None, created: datetime = IN_WEEK, **kw: Any) -> RegulatoryItem:  # type: ignore[no-untyped-def]
    r = RegulatoryItem(
        regulator=kw.pop("regulator", "SBP"),
        title=kw.pop("title", "AML circular"),
        dedupe_hash=uuid.uuid4().hex,
        opportunity_score=score,
        created_at=created,
        **kw,
    )
    db.add(r)
    db.commit()
    return r


def message(db, **kw: Any) -> OutreachMessage:  # type: ignore[no-untyped-def]
    m = OutreachMessage(created_at=kw.pop("created_at", IN_WEEK), **kw)
    db.add(m)
    db.commit()
    return m


@pytest.fixture
def week_data(db):  # type: ignore[no-untyped-def]
    """A realistic week: tenders through every stage, pipeline in two currencies, proposals on
    time and late, regulatory items in every score band, outreach sent and simulated."""
    # Tenders found last week: 5 (one sample, ignored); 3 relevant; 2 submitted+; 1 won, 1 lost.
    tender(db, title="Hospital ERP", is_it_related=True, score=85, stage="won")
    tender(db, title="Mobile app", is_it_related=True, score=72, stage="lost")
    tender(
        db,
        title="Web portal",
        is_it_related=True,
        score=55,
        stage="preparing",
        closing_at=NOW + timedelta(days=5),
    )
    tender(db, title="Road repair", is_it_related=False, score=10, stage="not_pursued")
    tender(db, title="Printer toner", is_it_related=True, score=30)
    tender(db, title="Sample", is_it_related=True, score=99, origin="sample")
    tender(db, title="Old ERP", is_it_related=True, score=90, created=BEFORE)  # outside period

    acc = account(db)
    opportunity(db, acc, stage="lead", value=Decimal("1000000"), currency="PKR", source="tender")
    opportunity(
        db, acc, stage="proposal", value=Decimal("2500000"), currency="PKR", source="inbound"
    )
    opportunity(db, acc, stage="proposal", value=Decimal("20000"), currency="USD", source="inbound")
    opportunity(
        db,
        acc,
        stage="won",
        value=Decimal("4000000"),
        currency="PKR",
        source="tender",
        closed_at=IN_WEEK,
    )
    opportunity(
        db,
        acc,
        stage="lost",
        value=Decimal("100"),
        currency="PKR",
        source="signal",
        closed_at=IN_WEEK,
    )
    opportunity(db, acc, stage="negotiation", value=None, source=None, title="No value")

    due = IN_WEEK + timedelta(days=1)
    proposals = (
        ("On time", "sent", due, IN_WEEK),
        ("Late", "sent", due, due + timedelta(hours=3)),
        ("Overdue", "in_review", BEFORE, None),  # overdue whatever the real clock says
        ("Due soon", "draft", NOW + timedelta(days=2), None),
    )
    for title, status, sla_due, sent in proposals:
        # One proposal per opportunity; these opportunities closed long ago (not in the period).
        holder = opportunity(db, acc, stage="lost", closed_at=BEFORE, title=f"For {title}")
        db.add(
            Proposal(
                opportunity_id=holder.id,
                title=title,
                status=status,
                sla_due_at=sla_due,
                sent_at=sent,
            )
        )
    db.commit()

    reg_item(db, 85, title="Cloud rules")
    reg_item(db, 75, regulator="PTA", title="Telecom data rules")
    reg_item(db, 50)
    reg_item(db, 20)
    reg_item(db, None, deadlines=[{"date": "2026-12-20", "description": "Report to SBP"}])

    for status in ("sent", "sent", "simulated", "failed"):
        message(db, direction="out", status=status, sent_at=IN_WEEK)
    message(db, direction="in", status="received", reply_category="interested")
    message(db, direction="in", status="received", reply_category="not_now")
    message(db, direction="in", status="received", is_bounce=True)
    db.add(
        ProductLead(
            account_id=acc.id,
            demo_status="held",
            demo_history=[
                {"status": "booked", "at": IN_WEEK.astimezone(UTC).isoformat()},
                {"status": "held", "at": (IN_WEEK + timedelta(days=1)).isoformat()},
            ],
        )
    )
    db.add(
        Signal(
            signal_type="hiring",
            title="Hiring 5 Flutter devs",
            company_name="Jazz",
            opportunity_score=88,
            created_at=IN_WEEK,
        )
    )
    db.commit()
    return acc


def test_overview_counts_every_an01_metric(week_data, as_role) -> None:
    client, _ = as_role("marketing")  # Analytics is readable by every role
    resp = client.get("/api/v1/analytics/overview", params=PERIOD)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["period"] == PERIOD

    t = data["tenders"]
    assert (t["found"], t["relevant"], t["submitted"], t["won"], t["lost"]) == (5, 3, 2, 1, 1)
    assert t["win_rate"] == 0.5
    assert {s["stage"]: s["count"] for s in t["by_stage"]}["preparing"] == 1
    assert [w["week"] for w in t["by_week"]] == ["2026-12-07"]
    assert t["by_week"][0] == {"week": "2026-12-07", "found": 5, "relevant": 3}

    p = data["pipeline"]
    assert p["open_count"] == 4
    assert {m["currency"]: m["value"] for m in p["open_value"]} == {
        "PKR": "3500000.00",
        "USD": "20000.00",
    }
    stage_rows = {(r["stage"], r["currency"]): r for r in p["by_stage"]}
    assert stage_rows[("proposal", "PKR")]["value"] == "2500000.00"
    assert stage_rows[("proposal", "USD")]["count"] == 1
    assert [r["stage"] for r in p["by_stage"]][0] == "lead"  # funnel order
    assert {r["source"] for r in p["by_source"]} == {"tender", "inbound", "unknown"}
    assert (p["won"], p["lost"], p["win_rate"]) == (1, 1, 0.5)
    assert p["won_value"] == [{"currency": "PKR", "value": "4000000.00"}]

    pr = data["proposals"]
    assert (pr["sent"], pr["on_time"], pr["late"], pr["overdue_now"] >= 1) == (2, 1, 1, True)
    assert pr["on_time_rate"] == 0.5

    rg = data["regulatory"]
    assert rg["total"] == 5
    assert {b["band"]: b["count"] for b in rg["by_score"]} == {
        "high": 2,
        "medium": 1,
        "low": 1,
        "unscored": 1,
    }
    assert {r["regulator"]: r["high"] for r in rg["by_regulator"]} == {"SBP": 1, "PTA": 1}

    o = data["outreach"]
    assert (o["sent"], o["simulated"], o["failed"]) == (2, 1, 1)
    assert (o["replies"], o["interested"], o["bounces"]) == (2, 1, 1)
    assert o["reply_rate"] == round(2 / 3, 4)
    assert o["demos"] == {"booked": 1, "held": 1, "trial": 0, "converted": 0}


def test_section_endpoints_and_period_validation(week_data, as_role) -> None:
    client, _ = as_role("bid_coordinator")
    assert client.get("/api/v1/analytics/tenders", params=PERIOD).json()["tenders"]["found"] == 5
    pipe = client.get("/api/v1/analytics/pipeline", params=PERIOD).json()
    assert pipe["pipeline"]["open_count"] == 4 and pipe["proposals"]["sent"] == 2
    assert client.get("/api/v1/analytics/outreach", params=PERIOD).json()["outreach"]["sent"] == 2

    bad = client.get(
        "/api/v1/analytics/overview", params={"start": "2026-12-10", "end": "2026-12-01"}
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "validation_error"
    huge = client.get(
        "/api/v1/analytics/overview", params={"start": "2020-01-01", "end": "2026-01-01"}
    )
    assert huge.status_code == 400


def test_default_period_is_last_90_days(db) -> None:
    period = analytics_service.make_period(now=NOW)
    assert period.end == date(2026, 12, 14)
    assert (period.end - period.start).days == 89


def test_analytics_requires_login(client) -> None:
    assert client.get("/api/v1/analytics/overview").status_code == 401


def test_empty_database_gives_zeros_not_errors(as_role) -> None:
    client, _ = as_role("architect")
    data = client.get("/api/v1/analytics/overview").json()
    assert data["tenders"]["found"] == 0 and data["tenders"]["win_rate"] is None
    assert data["pipeline"]["open_value"] == [] and data["proposals"]["on_time_rate"] is None
    assert data["outreach"]["reply_rate"] is None


# ------------------------------------------------------------------ AN-02
def test_weekly_digest_reaches_directors_once(week_data, db, make_user, fake_channels) -> None:
    d1 = make_user("director", email="d1@novulabs.net")
    d2 = make_user("director", "admin", email="d2@novulabs.net")
    make_user("director", email="gone@novulabs.net", is_active=False)
    make_user("bd_executive", email="bd@novulabs.net")

    users, sent = analytics_service.send_weekly_digest(db, NOW)
    assert users == 2
    assert sent == 4  # in-app + email for each active Director
    emails = sorted(e for e, _ in fake_channels["email"])
    assert emails == ["d1@novulabs.net", "d2@novulabs.net"]

    n = db.scalar(
        select(Notification).where(Notification.user_id == d1.id, Notification.channel == "in_app")
    )
    assert n is not None and n.type == "weekly_digest" and n.link == "/analytics"
    assert n.title == "Weekly digest 07 Dec - 13 Dec"
    body = n.body
    assert "Tenders found: 5; relevant (score 40+): 3; submitted: 2; won: 1" in body
    assert "Outreach: 2 sent, 1 simulated, 2 replies, 1 interested, 1 demos booked" in body
    assert "Tender [85] Hospital ERP" not in body  # won tenders are not "new opportunities"
    assert "Tender [55] Web portal" in body
    assert "Signal [88] Hiring 5 Flutter devs - Jazz" in body
    assert "Regulatory [85] SBP: Cloud rules" in body
    assert "tender - Web portal" in body
    assert "proposal - Due soon" in body
    assert "regulatory - SBP: Report to SBP" in body
    assert "Sample" not in body

    # Run twice (a retry or a second beat): nobody gets it again.
    assert analytics_service.send_weekly_digest(db, NOW) == (2, 0)
    assert d2.id  # both stayed active
    assert len(fake_channels["email"]) == 2


def test_weekly_digest_job_is_scheduled_monday_0900(db) -> None:
    from app.services import settings_service

    assert job_service.JOBS["weekly_digest"].schedule_key == "weekly_digest"
    assert settings_service.get(db, "schedules")["weekly_digest"] == "0 9 * * 1"
    assert "weekly_digest" in job_service.JOB_BODIES


def test_digest_preview_sends_nothing(week_data, as_role, db) -> None:
    client, _ = as_role("director")
    resp = client.get("/api/v1/analytics/weekly-digest/preview")
    assert resp.status_code == 200
    assert resp.json()["title"].startswith("Weekly digest")
    assert db.scalar(select(Notification).where(Notification.type == "weekly_digest")) is None


def test_last_week_boundaries() -> None:
    sunday_night = datetime(2026, 12, 13, 23, 30, tzinfo=PKT)
    assert analytics_service.last_week(sunday_night) == analytics_service.Period(
        date(2026, 11, 30), date(2026, 12, 6)
    )
    assert analytics_service.last_week(NOW).start == date(2026, 12, 7)


# ------------------------------------------------------------------ AN-03
def read_csv(resp) -> list[list[str]]:  # type: ignore[no-untyped-def]
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    text = resp.content.decode("utf-8")
    assert text.startswith("﻿")
    return list(csv.reader(io.StringIO(text[1:])))


def test_export_tenders_with_filters_and_audit(week_data, as_role, db) -> None:
    client, user = as_role("bd_executive")
    rows = read_csv(client.get("/api/v1/export/tenders.csv"))
    assert rows[0][:3] == ["title", "agency", "reference_no"]
    assert len(rows) == 1 + 7  # sample tenders are real rows in the list too

    filtered = read_csv(
        client.get(
            "/api/v1/export/tenders.csv",
            params={"q": "portal", "status": ["preparing"], "created_from": "2026-12-01"},
        )
    )
    assert [r[0] for r in filtered[1:]] == ["Web portal"]

    entry = db.scalar(
        select(AuditLog)
        .where(AuditLog.action == "export", AuditLog.user_id == user.id)
        .order_by(AuditLog.created_at.desc())
    )
    assert entry is not None and entry.entity_type == "tenders"
    assert entry.after["rows"] == 1
    assert entry.after["filters"]["q"] == "portal"


def test_export_respects_the_lists_own_permission(week_data, as_role) -> None:
    client, _ = as_role("marketing")
    assert client.get("/api/v1/export/proposals.csv").status_code == 403  # no Architect Assist
    assert client.get("/api/v1/export/tenders.csv").status_code == 200  # Tenders R
    assert client.get("/api/v1/export/analytics_pipeline_by_stage.csv").status_code == 200
    assert client.get("/api/v1/export/nope.csv").status_code == 404

    coord, _ = as_role("bid_coordinator")
    assert coord.get("/api/v1/export/product_leads.csv").status_code == 403  # no Product Lane


def test_export_chart_data(week_data, as_role) -> None:
    client, _ = as_role("director")
    rows = read_csv(client.get("/api/v1/export/analytics_regulatory_by_score.csv", params=PERIOD))
    assert rows == [
        ["band", "count"],
        ["high", "2"],
        ["medium", "1"],
        ["low", "1"],
        ["unscored", "1"],
    ]
    pipe = read_csv(client.get("/api/v1/export/analytics_pipeline_by_stage.csv", params=PERIOD))
    assert pipe[0] == ["stage", "currency", "count", "value"]


def test_every_export_entity_works_for_admin(week_data, as_role) -> None:
    client, _ = as_role("admin")
    names = client.get("/api/v1/export/entities").json()
    assert "contacts" in names and "analytics_tenders_by_week" in names
    for name in names:
        resp = client.get(f"/api/v1/export/{name}.csv")
        assert resp.status_code == 200, (name, resp.text)


def test_csv_injection_and_urdu(db, as_role) -> None:
    tender(db, title='=HYPERLINK("http://evil","x")', agency_name="محکمہ صحت پنجاب")
    client, _ = as_role("admin")
    rows = read_csv(client.get("/api/v1/export/tenders.csv"))
    assert rows[1][0].startswith("'=HYPERLINK")
    assert rows[1][1] == "محکمہ صحت پنجاب"


def test_safe_cell_values() -> None:
    assert export_service.safe_cell(None) == ""
    assert export_service.safe_cell(True) == "yes"
    assert export_service.safe_cell(-5) == "-5"
    assert export_service.safe_cell("-1+2") == "'-1+2"
    assert export_service.safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert export_service.safe_cell(Decimal("1.50")) == "1.50"
    assert export_service.safe_cell(date(2026, 1, 2)) == "2026-01-02"
    assert export_service.safe_cell(datetime(2026, 1, 1, 20, 0, tzinfo=UTC)) == "2026-01-02 01:00"


def test_export_row_cap(db, as_role, monkeypatch) -> None:
    for i in range(3):
        tender(db, title=f"T{i}")
    monkeypatch.setattr(export_service, "MAX_ROWS", 2)
    client, _ = as_role("admin")
    rows = read_csv(client.get("/api/v1/export/tenders.csv"))
    assert len(rows) == 1 + 2 + 1
    assert rows[-1][0].startswith("Only the first 2 rows")
