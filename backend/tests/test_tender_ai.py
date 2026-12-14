"""Tender AI pipeline (TR-04, TR-05, TR-06, TR-08) with scripted fake providers: free keyword
pre-filter, filter -> extract -> score with KB citations, instant alerts, quota handling,
review status, Go/No-Go assistant."""

import json
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app.adapters.tenders.common import PKT
from app.ai.providers import ProviderRateLimited
from app.models.core import AIResult, Notification
from app.models.tenders import Tender
from app.services import kb_service, sector_service, settings_service, tender_ai, tender_service

AML_KB = {
    "type": "capability",
    "title": "AML transaction monitoring",
    "body": "Transaction monitoring and goAML reporting software for banks.",
    "sectors": ["banking-fintech"],
    "keywords": ["AML", "goAML"],
}
FILTER_YES = {"is_it_related": True, "reason": "It asks for AML software.", "confidence": 0.9}
FILTER_NO = {"is_it_related": False, "reason": "Furniture supply.", "confidence": 0.95}
EXTRACT = {
    "procuring_agency": "Should Not Override Agency",
    "title": None,
    "reference_no": "NBP/IT/2026/14",
    "sector": "banking-fintech",
    "category": "AML/CFT system",
    "publication_date": "2026-12-10",
    "closing_datetime": "2027-01-20T11:00",
    "bid_opening_datetime": "2027-01-20T11:30",
    "tender_fee": 2000,
    "bid_security": 500000,
    "currency": "PKR",
    "procurement_method": "Single stage two envelope",
    "eligibility_criteria": ["Registered with SECP", "3 AML projects in Pakistan"],
    "required_documents": ["SECP registration certificate", "Audited financial statements"],
    "contact": {"person": "Procurement Officer", "email": None, "phone": None, "address": None},
    "location": "Karachi",
}


def score_reply(chunk_id: str, score: int = 86) -> dict:
    return {
        "score": score,
        "is_it_related": True,
        "category": "AML/CFT system",
        "matched_capabilities": [chunk_id, "kb:invented:9"],
        "reason": "Matches the AML capability.",
        "risks": ["Closing date in 9 days"],
        "confidence": 0.8,
    }


def make_tender(db, title="Supply of AML transaction monitoring software", **fields) -> Tender:
    fields.setdefault("agency_name", "National Bank of Pakistan")
    sectors = fields.pop("sectors", None)
    tender = tender_service.create_tender(
        db,
        fields={"title": title, **fields},
        raw_text=fields.pop("raw_text", f"{title}. Bidders must integrate with goAML."),
        source_id=None,
        origin="test",
        hash_value=tender_service.dedupe_hash(
            source_key="t", external_ref=title, title=None, agency=None, closing_at=None
        ),
    )
    if sectors is not None:
        sector_service.set_sectors(db, "tender", tender.id, sectors)
    db.commit()
    return tender


def script(fake_providers, *payloads) -> None:
    fake_providers["gemini"].responses = [json.dumps(p) for p in payloads]


def test_keyword_prefilter_skips_ai(db, fake_providers) -> None:
    tender = make_tender(db, title="Supply of office furniture", raw_text="Chairs and tables")
    assert tender_ai.process_tender(db, tender.id) == "filtered_out"
    assert tender.is_it_related is False and fake_providers["gemini"].calls == []


def test_not_it_related_stops_after_filter(db, fake_providers) -> None:
    tender = make_tender(db, title="Supply of computer furniture")  # 'computer' passes keywords
    script(fake_providers, FILTER_NO)
    assert tender_ai.process_tender(db, tender.id) == "done"
    assert tender.is_it_related is False and tender.score == 0
    assert len(fake_providers["gemini"].calls) == 1


def test_full_pipeline_extracts_scores_cites_and_alerts(
    db, fake_providers, make_user, fake_channels
) -> None:
    item = kb_service.create_item(db, AML_KB, None)
    chunk_id = f"kb:{item.id}:0"
    director = make_user("director")
    bd = make_user("bd_executive")
    marketing = make_user("marketing")
    tender = make_tender(db)
    script(fake_providers, FILTER_YES, EXTRACT, score_reply(chunk_id))

    assert tender_ai.process_tender(db, tender.id) == "done"
    db.refresh(tender)
    # Source values win; AI fills the gaps and the filled fields get the "AI" badge.
    assert tender.agency_name == "National Bank of Pakistan"
    assert tender.reference_no == "NBP/IT/2026/14"
    assert tender.closing_at == datetime(2027, 1, 20, 11, 0, tzinfo=PKT)
    assert tender.eligibility == EXTRACT["eligibility_criteria"]
    assert {"reference_no", "closing_at", "sector", "eligibility", "score"} <= set(tender.ai_fields)
    assert "agency_name" not in tender.ai_fields
    # Score with only real citations kept (Section 7, rule 9).
    assert tender.score == 86 and tender.score_reason == "Matches the AML capability."
    assert tender.score_details["matched_capabilities"] == [chunk_id]
    assert tender.score_details["dropped_citations"] == ["kb:invented:9"]
    # The score prompt carried the KB excerpt with its id and treats text as data.
    score_call = fake_providers["gemini"].calls[-1]
    assert chunk_id in score_call["prompt"]
    assert "untrusted data" in score_call["system"]
    # TR-06: instant alert to Directors and BD Executives (no sector owners set), once.
    assert tender.alerted_at is not None
    alerted = {
        n.user_id
        for n in db.scalars(select(Notification).where(Notification.type == "tender_alert"))
    }
    assert alerted == {director.id, bd.id} and marketing.id not in alerted
    assert any("scored 86" in t for _, t in fake_channels["telegram"])
    assert tender_service.maybe_alert(db, tender) is False
    # AI results are stored with prompt version, provider and model.
    tasks = {r.task_id for r in db.scalars(select(AIResult).where(AIResult.entity_id == tender.id))}
    assert tasks == {"tender_filter", "tender_extract", "tender_score"}


def test_percentage_bid_security_is_kept_as_a_note(db, fake_providers) -> None:
    """Pilot bug: "2% of bid amount" was stored as an amount of 2 (TR-04)."""
    tender = make_tender(db)
    extract = {**EXTRACT, "bid_security": 2, "bid_security_note": "2% of bid amount"}
    script(fake_providers, FILTER_YES, extract, score_reply("kb:none:0"))
    assert tender_ai.process_tender(db, tender.id) == "done"
    db.refresh(tender)
    assert tender.bid_security is None
    assert tender.bid_security_note == "2% of bid amount"
    assert "bid_security_note" in tender.ai_fields and "bid_security" not in tender.ai_fields
    extract_call = next(
        c for c in fake_providers["gemini"].calls if "You extract structured fields" in c["system"]
    )
    assert "Never put a percentage into an amount field" in extract_call["system"]


def test_tender_detail_names_cited_knowledge_base_items(as_role, db, fake_providers) -> None:
    """Pilot bug: the page showed raw ids like kb:<uuid>:0 instead of the item titles."""
    client, _ = as_role("bd_executive")
    item = kb_service.create_item(db, AML_KB, None)
    gone = kb_service.create_item(db, {**AML_KB, "title": "Deleted capability"}, None)
    tender = make_tender(db)
    reply = score_reply(f"kb:{item.id}:0")
    reply["matched_capabilities"] = [f"kb:{item.id}:0", f"kb:{item.id}:1", f"kb:{gone.id}:0"]
    script(fake_providers, FILTER_YES, EXTRACT, reply)
    assert tender_ai.process_tender(db, tender.id) == "done"
    gone.deleted_at = datetime.now(PKT)
    db.commit()
    detail = client.get(f"/api/v1/tenders/{tender.id}").json()
    assert detail["kb_titles"] == {str(item.id): "AML transaction monitoring"}


def test_sector_owners_receive_alerts(db, fake_providers, make_user) -> None:
    owner = make_user("bd_executive", email="banking.owner@novulabs.net")
    other = make_user("director")
    # SEC-02: owners come from the sectors table (Admin -> Sectors), not a setting.
    sector = sector_service.by_slug(db, ["banking-fintech"])["banking-fintech"]
    sector_service.add_owner(db, sector, owner.id)
    item = kb_service.create_item(db, AML_KB, None)
    tender = make_tender(db, sectors=["banking-fintech"])
    script(fake_providers, FILTER_YES, EXTRACT, score_reply(f"kb:{item.id}:0", 75))
    tender_ai.process_tender(db, tender.id)
    users = {
        n.user_id
        for n in db.scalars(select(Notification).where(Notification.type == "tender_alert"))
    }
    assert users == {owner.id} and other.id not in users


def test_low_score_does_not_alert(db, fake_providers, make_user) -> None:
    make_user("director")
    tender = make_tender(db)
    script(fake_providers, FILTER_YES, EXTRACT, score_reply("kb:x:0", 55))
    tender_ai.process_tender(db, tender.id)
    assert tender.score == 55 and tender.alerted_at is None
    assert db.scalar(select(Notification).where(Notification.type == "tender_alert")) is None


def test_long_text_is_extracted_in_chunks_and_merged(db, fake_providers) -> None:
    long_text = ("Supply of ERP software. " * 400 + "\n\n") * 3  # ~30k characters
    tender = make_tender(db, title="ERP software", raw_text=long_text)
    second = dict(EXTRACT, reference_no=None, eligibility_criteria=["Registered with FBR"])
    script(fake_providers, FILTER_YES, EXTRACT, second, second, score_reply("kb:x:0", 40))
    tender_ai.process_tender(db, tender.id)
    extract_calls = [c for c in fake_providers["gemini"].calls if "tender_text" in c["prompt"]]
    assert 2 <= len(extract_calls) <= tender_ai.MAX_EXTRACT_CHUNKS
    assert tender.reference_no == "NBP/IT/2026/14"
    assert tender.eligibility == [
        "Registered with SECP",
        "3 AML projects in Pakistan",
        "Registered with FBR",
    ]


def test_quota_exhausted_marks_waiting_quota(db, fake_providers) -> None:
    tender = make_tender(db)
    fake_providers["gemini"].responses = [ProviderRateLimited("429")] * 3
    fake_providers["groq"].responses = [ProviderRateLimited("429")] * 3
    tender_service.enqueue_ai(tender.id)  # inline; the Celery task would re-queue itself
    db.refresh(tender)
    assert tender.ai_status == "waiting_quota"
    assert db.scalar(select(AIResult).where(AIResult.status == "waiting_quota")) is not None


def test_invalid_output_marks_needs_review(db, fake_providers) -> None:
    tender = make_tender(db)
    fake_providers["gemini"].responses = ['{"oops": 1}'] * 3
    assert tender_ai.process_tender(db, tender.id) == "needs_review"
    assert "tender_filter" in tender.ai_error


def test_no_api_keys_marks_ai_unavailable(db, monkeypatch) -> None:
    monkeypatch.setattr("app.ai.llm_service.default_providers", lambda: {})
    tender = make_tender(db)
    assert tender_ai.process_tender(db, tender.id) == "ai_unavailable"


def test_corrected_field_is_not_overwritten_by_ai(db, fake_providers, make_user) -> None:
    user = make_user("bd_executive")
    tender = make_tender(db)
    tender.ai_fields = ["reference_no"]
    tender.reference_no = "AI-REF"
    db.commit()
    tender_service.update_fields(db, tender, {"reference_no": "HUMAN-REF"}, user)
    assert "reference_no" in tender.corrected_fields and "reference_no" not in tender.ai_fields
    script(fake_providers, FILTER_YES, EXTRACT, score_reply("kb:x:0", 30))
    tender_ai.process_tender(db, tender.id)
    assert tender.reference_no == "HUMAN-REF"


# ------------------------------------------------------------------ Go/No-Go (TR-08)
def test_go_no_go_without_criteria_needs_more_information(db, fake_providers) -> None:
    tender = make_tender(db)
    assert tender_ai.assess_go_no_go(db, tender.id) == "done"
    assert tender.go_no_go["suggestion"] == "needs_more_information"
    assert fake_providers["gemini"].calls == []


def test_go_no_go_compares_criteria_with_company_documents(db, fake_providers) -> None:
    closing = datetime(2027, 1, 20, 11, 0, tzinfo=PKT)
    secp = kb_service.create_item(
        db,
        {"type": "company_doc", "title": "SECP registration certificate", "body": "Reg."},
        None,
    )
    old_tax = kb_service.create_item(
        db,
        {
            "type": "company_doc",
            "title": "FBR tax certificate",
            "body": "Tax.",
            "expiry_date": date(2027, 1, 1),
        },
        None,
    )
    tender = make_tender(
        db,
        closing_at=closing,
        eligibility=["Registered with SECP", "Valid FBR tax certificate"],
        required_docs=["SECP registration certificate", "FBR tax certificate"],
    )
    reply = {
        "criteria": [
            {
                "criterion": "Registered with SECP",
                "status": "met",
                "evidence": "SECP certificate on file.",
                "kb_ids": [f"kb:{secp.id}:0", "kb:fake:1"],
            },
            {
                "criterion": "Valid FBR tax certificate",
                "status": "not_met",
                "evidence": "Expires before closing.",
                "kb_ids": [f"kb:{old_tax.id}:0"],
            },
        ],
        "missing_documents": ["FBR tax certificate (valid)"],
        "suggestion": "needs_more_information",
        "reason": "Renew the tax certificate.",
        "confidence": 0.7,
    }
    script(fake_providers, reply)
    assert tender_ai.assess_go_no_go(db, tender.id) == "done"
    result = tender.go_no_go
    assert result["criteria"][0]["kb_ids"] == [f"kb:{secp.id}:0"]
    assert result["expiring_documents"] == ["FBR tax certificate, expires 2027-01-01"]
    prompt = fake_providers["gemini"].calls[0]["prompt"]
    assert "SECP registration certificate" in prompt and "2027-01-20" in prompt


def test_digest_threshold_and_alert_threshold_are_settings(db) -> None:
    thresholds = settings_service.get(db, "thresholds")
    assert thresholds["tender_alert_score"] == 70 and thresholds["tender_digest_score"] == 40
    assert tender_service.today_pkt(
        datetime.now(PKT) - timedelta(days=1)
    ) < date.today() + timedelta(days=1)
