"""Regulatory Watch (RW-01..RW-07, RW-09) with the real SBP and FMU page fixtures.

HTTP is mocked with respx; AI answers come from scripted fake providers.
"""

import json
from datetime import date, timedelta
from pathlib import Path

import fitz
import httpx
import pytest
import respx
from sqlalchemy import func, select

from app.adapters.regulatory.generic_list import GenericRegulatoryAdapter
from app.adapters.tenders.common import find_date
from app.models.accounts import Signal, Task
from app.models.core import Notification, Source, StoredFile
from app.models.regulatory import RegulatoryImpact, RegulatoryItem
from app.seed import REGULATORY_SOURCES
from app.services import (
    account_service,
    reg_crawl_service,
    regulatory_ai,
    regulatory_service,
    sector_service,
)

FIXTURES = Path(__file__).parent / "fixtures"
SBP = "https://www.sbp.org.pk"
FMU = "https://www.fmu.gov.pk"
SBP_LIST = FIXTURES.joinpath("sbp/circulars.html").read_bytes()
SBP_DETAIL = FIXTURES.joinpath("sbp/circular_detail.html").read_bytes()
FMU_LIST = FIXTURES.joinpath("fmu/circulars.html").read_bytes()
SBP_CONFIG = next(s for s in REGULATORY_SOURCES if s["name"] == "SBP circulars")["config"]
FMU_CONFIG = next(s for s in REGULATORY_SOURCES if s["name"] == "FMU circulars")["config"]


def pdf(text: str) -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def summary(**over) -> dict:
    out = {
        "summary": "The CTR reporting threshold rises to PKR 3 million for all banks and "
        "exchange companies, with immediate effect.",
        "what_changed": ["CTR threshold raised to PKR 3 million"],
        "affected_account_types": ["bank", "exchange-company", "spaceship-yard"],
        "sectors": ["banking-fintech"],
        "deadlines": [
            {"date": (date.today() + timedelta(days=40)).isoformat(), "description": "Comply"},
            {"date": "not-a-date", "description": "dropped"},
        ],
        "opportunity_score": 72,
        "reason": "Banks must update CTR rules in their AML systems.",
        "matching_offers": [{"kb_id": "kb:invented:1", "offer": "Made up", "why": ""}],
        "advisory_email": "Dear client, the CTR threshold changed. [TO CONFIRM]",
        "linkedin_post": "SBP raised the CTR threshold.",
        "confidence": 0.8,
    }
    out.update(over)
    return out


# ------------------------------------------------------------------ adapters
def test_sbp_list_and_detail_parse() -> None:
    adapter = GenericRegulatoryAdapter(SBP, SBP_CONFIG, None)  # type: ignore[arg-type]
    items = adapter.parse_list(SBP_LIST)
    assert len(items) == 30
    first = items[0]
    assert first.title == "Additional Export of 416,000 MT of Sugar"
    assert first.external_ref == "EPD Circular Letter No. 19 of 2026"
    assert first.url == f"{SBP}/circulars/epd-circular-letter-no-19-of-2026"
    assert first.published_at is not None and first.published_at.date() == date(2026, 12, 3)
    docs = adapter.detail_attachments(SBP_DETAIL, first.url)
    assert [d.url for d in docs] == [f"{SBP}/assets/documents/circulars/BPRD-2026-CL24-Annex.pdf"]
    text = adapter.detail_text(SBP_DETAIL)
    assert "rupees three million" in text and "Monetary Policy" not in text


def test_fmu_table_parse_skips_header_and_keeps_annexures() -> None:
    adapter = GenericRegulatoryAdapter(FMU, FMU_CONFIG, None)  # type: ignore[arg-type]
    items = adapter.parse_list(FMU_LIST)
    assert len(items) >= 20
    assert all(i.external_ref and "Circular No." in i.external_ref for i in items)
    first = items[0]
    assert first.title == "Currency Transaction Reports (CTRs) Reporting Threshold"
    assert first.url.endswith("FMU_Circular_No_03_2026.pdf")
    assert first.published_at is not None and first.published_at.date() == date(2026, 11, 11)
    assert [a.url for a in first.extra["attachments"]][0].endswith(
        "CTR_Reporting_Threshold_Notification.pdf"
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("December 03 2026 | EPD | Circular Letters", date(2026, 12, 3)),
        ("Nov 11 2026", date(2026, 11, 11)),
        ("July 28 2026", date(2026, 7, 28)),
        ("Issued on 05-Jan-2027 by the board", date(2027, 1, 5)),
        ("no date here", None),
    ],
)
def test_find_date(text: str, expected: date | None) -> None:
    assert find_date(text) == expected


# ------------------------------------------------------------------ crawl (RW-01, RW-02, RW-07)
@pytest.fixture
def sbp_source(db) -> Source:
    source = Source(
        module="regulatory",
        name="SBP circulars",
        adapter_key="generic_regulatory:sbp",
        base_url=SBP,
        config={**SBP_CONFIG, "max_items": 2},
        account_type_slugs=["bank", "microfinance-bank"],
    )
    db.add(source)
    db.flush()
    sector_service.set_sectors(db, "source", source.id, ["banking-fintech"])
    db.commit()
    return source


def mock_sbp() -> None:
    respx.get(f"{SBP}/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(f"{SBP}/circulars/index.asp").mock(
        return_value=httpx.Response(200, content=SBP_LIST, headers={"content-type": "text/html"})
    )
    respx.get(url__regex=rf"{SBP}/circulars/[a-z0-9-]+$").mock(
        return_value=httpx.Response(200, content=SBP_DETAIL, headers={"content-type": "text/html"})
    )
    respx.get(f"{SBP}/assets/documents/circulars/BPRD-2026-CL24-Annex.pdf").mock(
        return_value=httpx.Response(
            200,
            content=pdf("Notification: CTR threshold three million rupees"),
            headers={"content-type": "application/pdf"},
        )
    )


@respx.mock
def test_crawl_stores_items_once_with_documents_and_source_sectors(
    db, sbp_source, monkeypatch
) -> None:
    queued: list = []
    monkeypatch.setattr(regulatory_service, "enqueue_ai", queued.append)
    mock_sbp()
    found, new = reg_crawl_service.crawl_regulatory_source(db, sbp_source)
    assert (found, new) == (2, 2)
    items = list(db.scalars(select(RegulatoryItem).order_by(RegulatoryItem.published_at.desc())))
    assert [i.regulator for i in items] == ["SBP", "SBP"]
    first = items[0]
    assert first.ref_no == "EPD Circular Letter No. 19 of 2026"
    assert "rupees three million" in first.raw_text  # detail text
    assert "CTR threshold three million rupees" in first.raw_text  # PDF text (RW-02)
    stored = db.get(StoredFile, first.file_id)
    assert stored is not None and stored.mime_type == "application/pdf"
    # RW-07: the source's sectors are inherited and marked as such.
    tags = sector_service.get_sector_tags(db, "regulatory_item", first.id)
    assert {"slug": "banking-fintech", "name": "Banking and Fintech", "source": "source"} in tags
    assert sorted(queued) == sorted(i.id for i in items)
    # Running again stores nothing new (RW-02 dedupe).
    queued.clear()
    assert reg_crawl_service.crawl_regulatory_source(db, sbp_source) == (2, 0)
    assert queued == [] and db.scalar(select(func.count()).select_from(RegulatoryItem)) == 2
    assert sbp_source.last_status == "ok"


# ------------------------------------------------------------------ AI, links, tasks
def make_item(db, source: Source | None = None, title: str = "CTR threshold") -> RegulatoryItem:
    item = regulatory_service.create_item(
        db,
        fields={"regulator": "SBP", "title": title, "ref_no": "BPRD CL 24"},
        raw_text="The CTR threshold is increased to rupees three million.",
        source=source,
        hash_value=regulatory_service.dedupe_hash("t", None, "BPRD CL 24", title),
        origin="test",
    )
    db.commit()
    return item


def test_summary_links_accounts_creates_tasks_and_drafts(
    db, fake_providers, make_user, fake_channels
) -> None:
    owner = make_user("bd_executive")
    bank = account_service.find_or_create(db, "Alpha Bank Limited", type_slug="bank")
    bank.owner_id = owner.id
    xchg = account_service.find_or_create(db, "Beta Exchange Company", type_slug="exchange-company")
    school = account_service.find_or_create(db, "Gamma School", type_slug="school")
    db.commit()
    item = make_item(db)
    fake_providers["gemini"].responses = [json.dumps(summary())]

    assert regulatory_ai.process_item(db, item.id) == "done"
    db.refresh(item)
    # RW-09: unknown account types are dropped, deadlines must be dates, citations real.
    assert item.affected_entity_types == ["bank", "exchange-company"]
    assert item.ai_details["dropped_account_types"] == ["spaceship-yard"]
    assert len(item.deadlines) == 1
    assert item.matched_kb_ids == [] and item.ai_details["dropped_citations"] == ["kb:invented:1"]
    assert item.opportunity_score == 72 and item.advisory_draft and item.linkedin_draft
    # The prompt listed account types and sectors from the database.
    call = fake_providers["gemini"].calls[-1]
    assert "- microfinance-bank: Microfinance Bank" in call["prompt"]
    assert "- healthcare-pharma:" in call["prompt"]
    # RW-04: impacts and a regulatory signal per affected account, none for the school.
    linked = set(
        db.scalars(
            select(RegulatoryImpact.account_id).where(
                RegulatoryImpact.regulatory_item_id == item.id
            )
        )
    )
    assert linked == {bank.id, xchg.id} and school.id not in linked
    signal = db.scalar(select(Signal).where(Signal.account_id == bank.id))
    assert signal.signal_type == "regulatory" and signal.score == 72
    # RW-05: score >= 60 creates a task per linked account, for the account owner.
    tasks = list(db.scalars(select(Task).where(Task.entity_id == item.id)))
    assert len(tasks) == 2
    assert {t.assignee_id for t in tasks if "Alpha Bank" in t.title} == {owner.id}
    assert db.scalar(
        select(Notification).where(
            Notification.user_id == owner.id, Notification.type == "task_assigned"
        )
    )
    # Processing again does not duplicate tasks or impacts.
    fake_providers["gemini"].responses = [json.dumps(summary())]
    regulatory_ai.process_item(db, item.id)
    assert db.scalar(select(func.count()).select_from(Task)) == 2
    assert db.scalar(select(func.count()).select_from(RegulatoryImpact)) == 2


def test_low_score_creates_no_tasks(db, fake_providers) -> None:
    account_service.find_or_create(db, "Alpha Bank Limited", type_slug="bank")
    db.commit()
    item = make_item(db)
    fake_providers["gemini"].responses = [
        json.dumps(summary(opportunity_score=20, advisory_email="", linkedin_post=""))
    ]
    regulatory_ai.process_item(db, item.id)
    assert db.scalar(select(func.count()).select_from(RegulatoryImpact)) == 1
    assert db.scalar(select(func.count()).select_from(Task)) == 0


def test_non_finance_generic_source_uses_database_account_types(db, fake_providers) -> None:
    """Acceptance (Section 12): a non-finance regulator configured as a generic source."""
    sector_service.create_account_type(db, {"name": "Diagnostic laboratory"})
    lab = account_service.find_or_create(db, "Delta Diagnostics", type_slug="diagnostic-laboratory")
    db.commit()
    source = Source(
        module="regulatory",
        name="DRAP notices",
        adapter_key="generic_regulatory:drap",
        base_url="https://drap.example",
        config={"regulator": "DRAP", "row_selector": "li", "fields": {"title": "a"}},
        account_type_slugs=["pharma-company", "hospital"],
    )
    db.add(source)
    db.commit()
    item = make_item(db, source, title="Registration of diagnostic kits")
    fake_providers["gemini"].responses = [
        json.dumps(
            summary(
                affected_account_types=["diagnostic-laboratory", "pharma-company"],
                sectors=["healthcare-pharma"],
            )
        )
    ]
    regulatory_ai.process_item(db, item.id)
    db.refresh(item)
    assert item.affected_entity_types == ["diagnostic-laboratory", "pharma-company"]
    prompt = fake_providers["gemini"].calls[-1]["prompt"]
    assert "- diagnostic-laboratory: Diagnostic laboratory" in prompt
    assert "pharma-company, hospital" in prompt  # the source's own types as a hint
    assert db.scalar(select(RegulatoryImpact.account_id)) == lab.id
    assert "healthcare-pharma" in sector_service.get_sectors(db, "regulatory_item", item.id)


def test_no_valid_type_falls_back_to_source_types(db, fake_providers, sbp_source) -> None:
    item = make_item(db, sbp_source)
    fake_providers["gemini"].responses = [json.dumps(summary(affected_account_types=["nope"]))]
    regulatory_ai.process_item(db, item.id)
    db.refresh(item)
    assert item.affected_entity_types == ["bank", "microfinance-bank"]
    assert item.ai_details["account_types_from_source"] is True


def test_invalid_output_needs_review(db, fake_providers) -> None:
    item = make_item(db)
    fake_providers["gemini"].responses = ['{"summary": "x"}'] * 3
    fake_providers["groq"].responses = ['{"summary": "x"}'] * 3
    assert regulatory_ai.process_item(db, item.id) == "needs_review"


# ------------------------------------------------------------------ API
def test_api_roles_edit_calendar_and_correction(db, as_role, fake_providers) -> None:
    item = make_item(db)
    fake_providers["gemini"].responses = [json.dumps(summary())]
    regulatory_ai.process_item(db, item.id)

    reader, _ = as_role("bid_coordinator")  # Regulatory R
    listed = reader.get("/api/v1/regulatory", params={"sector": "banking-fintech"}).json()
    assert listed["total"] == 1 and listed["items"][0]["sectors"] == ["banking-fintech"]
    assert (
        reader.patch(f"/api/v1/regulatory/{item.id}", json={"status": "reviewed"}).status_code
        == 403
    )
    cal = reader.get("/api/v1/regulatory/calendar").json()
    assert len(cal) == 1 and cal[0]["item_id"] == str(item.id)

    writer, _ = as_role("marketing")  # Regulatory W
    resp = writer.patch(
        f"/api/v1/regulatory/{item.id}",
        json={"opportunity_score": 40, "status": "reviewed", "affected_entity_types": ["bank"]},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "reviewed" and "opportunity_score" in data["corrected_fields"]
    bad = writer.patch(f"/api/v1/regulatory/{item.id}", json={"affected_entity_types": ["x"]})
    assert bad.status_code == 400
    detail = writer.get(f"/api/v1/regulatory/{item.id}").json()
    assert detail["sector_tags"][0]["slug"] == "banking-fintech"


def test_manual_item_is_processed_and_duplicates_rejected(as_role, fake_providers) -> None:
    client, _ = as_role("architect")
    fake_providers["gemini"].responses = [json.dumps(summary())]
    body = {"regulator": "PTA", "title": "Telecom data retention rules", "text": "Keep logs."}
    resp = client.post("/api/v1/regulatory", json=body)
    assert resp.status_code == 201, resp.text
    item = client.get(f"/api/v1/regulatory/{resp.json()['id']}").json()
    assert item["ai_status"] == "done" and item["summary"]
    assert client.post("/api/v1/regulatory", json=body).status_code == 409
