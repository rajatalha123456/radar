"""Tender Radar API per role (NFR-03): list, manual add/upload, edits with AI badges, stages,
Go/No-Go decision (Director), checklist, bid pack, award, Today, board, accounts."""

import io
import zipfile
from datetime import datetime, timedelta

import pymupdf as fitz
import pytest
from docx import Document
from sqlalchemy import select

from app.adapters.tenders.common import PKT
from app.core.db import utcnow
from app.models.core import AIResult
from app.models.tenders import Tender, TenderEvent
from app.services import kb_service, sector_service, tender_service

ROLES = ["admin", "director", "architect", "bd_executive", "bid_coordinator", "marketing"]
WRITERS = {"admin", "architect", "bd_executive", "bid_coordinator"}


def make_tender(db, title="ERP software for HEC", **fields) -> Tender:
    sectors = fields.pop("sectors", None)
    tender = tender_service.create_tender(
        db,
        fields={"title": title, "agency_name": "Higher Education Commission (HEC)", **fields},
        raw_text=title,
        source_id=None,
        origin="test",
        hash_value=tender_service.dedupe_hash(
            source_key="api", external_ref=title, title=None, agency=None, closing_at=None
        ),
    )
    if sectors is not None:
        sector_service.set_sectors(db, "tender", tender.id, sectors)
    db.commit()
    return tender


@pytest.mark.parametrize("role", ROLES)
def test_every_role_can_read_tenders(as_role, db, role) -> None:
    make_tender(db)
    client, _ = as_role(role)
    resp = client.get("/api/v1/tenders")
    assert resp.status_code == 200 and resp.json()["total"] == 1


@pytest.mark.parametrize("role", ROLES)
def test_manual_add_needs_write(as_role, role) -> None:
    client, _ = as_role(role)
    resp = client.post("/api/v1/tenders", json={"title": "Website redesign for SECP"})
    assert resp.status_code == (201 if role in WRITERS else 403), resp.text


def test_manual_add_runs_pipeline_and_rejects_duplicates(as_role, db) -> None:
    client, user = as_role("bd_executive")
    body = {"title": "Supply of office chairs", "agency_name": "FBR"}
    resp = client.post("/api/v1/tenders", json=body)
    assert resp.status_code == 201
    data = resp.json()
    assert data["origin"] == "manual" and data["owner_id"] == str(user.id)
    assert data["ai_status"] == "filtered_out"  # no IT keyword: no AI call
    assert client.post("/api/v1/tenders", json=body).status_code == 409


def test_upload_advert_pdf_extracts_text(as_role) -> None:
    client, _ = as_role("bid_coordinator")
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Tender notice: chairs and tables for the office.")
    pdf = doc.tobytes()
    doc.close()
    resp = client.post(
        "/api/v1/tenders/upload",
        data={"title": "Office furniture tender", "agency_name": "WAPDA"},
        files={"file": ("advert.pdf", pdf, "application/pdf")},
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert "chairs and tables" in data["raw_text"]
    assert (
        data["files"][0]["kind"] == "advert" and data["files"][0]["mime_type"] == "application/pdf"
    )


def test_list_filters_sort_and_search(as_role, db) -> None:
    a = make_tender(db, "AML system for NBP", sectors=["banking-fintech"])
    a.score, a.is_it_related = 88, True
    b = make_tender(db, "Hospital website", sectors=["healthcare-pharma"])
    b.score, b.is_it_related = 45, True
    c = make_tender(db, "Road repair")
    c.is_it_related = False
    db.commit()
    client, _ = as_role("marketing")
    titles = lambda r: [i["title"] for i in r.json()["items"]]  # noqa: E731
    assert titles(client.get("/api/v1/tenders?sort=-score&it_only=true")) == [a.title, b.title]
    assert titles(client.get("/api/v1/tenders?min_score=70")) == [a.title]
    assert titles(client.get("/api/v1/tenders?sector=healthcare-pharma")) == [b.title]
    assert titles(client.get("/api/v1/tenders?q=road")) == [c.title]
    item = client.get("/api/v1/tenders?q=AML").json()["items"][0]
    assert item["days_left"] is None and item["score"] == 88


def test_edit_ai_field_removes_badge_and_stores_correction(as_role, db) -> None:
    tender = make_tender(db)
    tender.ai_fields = ["reference_no", "score"]
    tender.reference_no = "AI-1"
    db.add(
        AIResult(
            task_id="tender_extract",
            prompt_version="1",
            status="ok",
            entity_type="tender",
            entity_id=tender.id,
            input_hash="x",
            output={"reference_no": "AI-1"},
            valid=True,
        )
    )
    db.commit()
    client, _ = as_role("architect")
    resp = client.patch(f"/api/v1/tenders/{tender.id}", json={"reference_no": "REAL-7"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["reference_no"] == "REAL-7"
    assert "reference_no" not in data["ai_fields"] and "reference_no" in data["corrected_fields"]
    result = db.scalar(select(AIResult).where(AIResult.entity_id == tender.id))
    db.refresh(result)
    corrected = dict(result.corrected_output)
    assert set(corrected.pop("_corrected_at")) == {"reference_no"}
    assert corrected == {"reference_no": "REAL-7", "_ai_values": {"reference_no": "AI-1"}}

    resp = client.post(f"/api/v1/tenders/{tender.id}/score", json={"score": 20, "reason": "No."})
    assert resp.json()["score"] == 20 and "score" in resp.json()["corrected_fields"]


def test_director_cannot_edit_but_marketing_cannot_either(as_role, db) -> None:
    tender = make_tender(db)
    for role in ("director", "marketing"):
        client, _ = as_role(role)
        assert (
            client.patch(f"/api/v1/tenders/{tender.id}", json={"title": "x" * 5}).status_code == 403
        )


def test_stage_changes_are_logged_with_reason(as_role, db) -> None:
    tender = make_tender(db)
    client, user = as_role("bd_executive")
    assert (
        client.post(f"/api/v1/tenders/{tender.id}/stage", json={"stage": "reviewing"}).status_code
        == 422
    )  # reason required
    resp = client.post(
        f"/api/v1/tenders/{tender.id}/stage",
        json={"stage": "reviewing", "reason": "Looks relevant"},
    )
    assert resp.status_code == 200
    assert resp.json()["stage"] == "reviewing" and resp.json()["owner_id"] == str(user.id)
    events = client.get(f"/api/v1/tenders/{tender.id}/events").json()
    change = next(e for e in events if e["type"] == "stage_change")
    assert change["data"] == {"from": "new", "to": "reviewing", "reason": "Looks relevant"}


def test_preparing_needs_go_decision_by_director(as_role, db, fake_channels) -> None:
    tender = make_tender(db)
    bd, _ = as_role("bd_executive")
    url = f"/api/v1/tenders/{tender.id}"
    assert bd.post(f"{url}/stage", json={"stage": "go_no_go", "reason": "Ready"}).status_code == 200
    resp = bd.post(f"{url}/stage", json={"stage": "preparing", "reason": "Start"})
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "decision_required"
    assert bd.post(f"{url}/go-no-go", json={"decision": "go", "reason": "Fit"}).status_code == 403

    director, d_user = as_role("director")
    resp = director.post(f"{url}/go-no-go", json={"decision": "go", "reason": "Strong fit"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["decision"] == "go" and data["stage"] == "preparing"
    assert data["decided_by"] == str(d_user.id)
    types = [
        e.type for e in db.scalars(select(TenderEvent).where(TenderEvent.tender_id == tender.id))
    ]
    assert "decision" in types


def test_admin_can_decide_no_go(as_role, db) -> None:
    tender = make_tender(db)
    client, _ = as_role("admin")
    resp = client.post(
        f"/api/v1/tenders/{tender.id}/go-no-go", json={"decision": "no_go", "reason": "Too big"}
    )
    assert resp.json()["stage"] == "not_pursued"


def test_go_no_go_assistant_can_be_run_by_director(as_role, db) -> None:
    tender = make_tender(db)
    client, _ = as_role("director")
    resp = client.post(f"/api/v1/tenders/{tender.id}/go-no-go/assess")
    assert resp.status_code == 202
    assert resp.json()["go_no_go_status"] == "done"  # no criteria: answered without AI
    marketing, _ = as_role("marketing")
    assert marketing.post(f"/api/v1/tenders/{tender.id}/go-no-go/assess").status_code == 403


def test_checklist_generation_matches_company_documents(as_role, db) -> None:
    secp = kb_service.create_item(
        db, {"type": "company_doc", "title": "SECP incorporation certificate", "body": "x"}, None
    )
    closing = utcnow() + timedelta(days=30)
    kb_service.create_item(
        db,
        {
            "type": "company_doc",
            "title": "FBR income tax certificate",
            "body": "x",
            "expiry_date": (closing - timedelta(days=5)).date(),
        },
        None,
    )
    tender = make_tender(
        db,
        closing_at=closing,
        required_docs=[
            "Copy of SECP incorporation certificate",
            "FBR income tax certificate",
            "Affidavit",
        ],
    )
    client, _ = as_role("bid_coordinator")
    items = client.post(f"/api/v1/tenders/{tender.id}/checklist/generate").json()
    by_item = {i["item"]: i for i in items}
    assert by_item["Copy of SECP incorporation certificate"]["kb_item_id"] == str(secp.id)
    assert by_item["Copy of SECP incorporation certificate"]["status"] == "ready"
    assert by_item["FBR income tax certificate"]["status"] == "missing"  # expires before closing
    assert "expires" in by_item["FBR income tax certificate"]["notes"]
    assert by_item["Affidavit"]["kb_item_id"] is None
    # Generating again does not duplicate items.
    assert len(client.post(f"/api/v1/tenders/{tender.id}/checklist/generate").json()) == 3

    affidavit = by_item["Affidavit"]["id"]
    resp = client.patch(
        f"/api/v1/tenders/{tender.id}/checklist",
        json={
            "update": [{"id": affidavit, "status": "ready", "notes": "Signed"}],
            "add": [{"item": "Integrity pact"}],
            "delete": [by_item["FBR income tax certificate"]["id"]],
        },
    )
    assert resp.status_code == 200
    final = {i["item"]: i for i in resp.json()}
    assert final["Affidavit"]["status"] == "ready" and "Integrity pact" in final
    assert "FBR income tax certificate" not in final
    marketing, _ = as_role("marketing")
    assert marketing.get(f"/api/v1/tenders/{tender.id}/checklist").status_code == 200
    assert marketing.post(f"/api/v1/tenders/{tender.id}/checklist/generate").status_code == 403


def test_bid_pack_exports_docx_and_zip(as_role, db) -> None:
    kb_service.create_item(
        db,
        {"type": "text_block", "title": "Company profile", "body": "NovuLabs builds software."},
        None,
    )
    kb_service.upload_item(
        db,
        b"SECP certificate text",
        "secp.txt",
        {"type": "company_doc", "title": "SECP incorporation certificate"},
        None,
    )
    tender = make_tender(db, required_docs=["SECP incorporation certificate"])
    client, _ = as_role("bid_coordinator")
    resp = client.post(f"/api/v1/tenders/{tender.id}/bid-pack")
    assert resp.status_code == 201, resp.text
    ids = resp.json()

    docx_resp = client.get(f"/api/v1/files/{ids['docx_file_id']}")
    assert docx_resp.status_code == 200
    text = "\n".join(p.text for p in Document(io.BytesIO(docx_resp.content)).paragraphs)
    assert "Bid pack: ERP software for HEC" in text
    assert "NovuLabs builds software." in text and "[TO CONFIRM]" in text

    zip_resp = client.get(f"/api/v1/files/{ids['zip_file_id']}")
    names = zipfile.ZipFile(io.BytesIO(zip_resp.content)).namelist()
    assert any(n.endswith(".docx") for n in names)
    assert "company-documents/secp.txt" in names
    files = client.get(f"/api/v1/tenders/{tender.id}").json()["files"]
    assert sorted(f["kind"] for f in files) == ["bid_pack", "bid_pack"]


def test_award_is_recorded(as_role, db) -> None:
    tender = make_tender(db)
    client, _ = as_role("bd_executive")
    resp = client.post(
        f"/api/v1/tenders/{tender.id}/award",
        json={"winner_name": "Acme Pvt Ltd", "amount": "12500000", "awarded_at": "2027-02-01"},
    )
    assert resp.status_code == 200 and resp.json()["winner_name"] == "Acme Pvt Ltd"
    detail = client.get(f"/api/v1/tenders/{tender.id}").json()
    assert detail["award"]["amount"] == "12500000.00"


def test_today_and_board(as_role, db) -> None:
    client, user = as_role("bd_executive")
    high = make_tender(db, "AML system")
    high.score = 90
    soon = make_tender(db, "Web portal", closing_at=datetime.now(PKT) + timedelta(days=3))
    soon.stage, soon.owner_id = "preparing", user.id
    db.commit()
    today = client.get("/api/v1/tenders/today").json()
    assert [t["title"] for t in today["high_score"]] == ["AML system"]
    assert [t["title"] for t in today["deadlines_this_week"]] == ["Web portal"]
    assert today["deadlines_this_week"][0]["days_left"] == 3
    assert today["my_open_tenders"] == 1
    board = {c["stage"]: c for c in client.get("/api/v1/tenders/board").json()}
    assert board["new"]["total"] == 1 and board["preparing"]["items"][0]["title"] == "Web portal"
    assert len(board) == 9


def test_accounts_are_readable_with_signals(as_role, db) -> None:
    tender = make_tender(db)
    client, _ = as_role("bid_coordinator")  # R on accounts
    accounts = client.get("/api/v1/accounts").json()
    assert accounts["total"] == 1
    account = client.get(f"/api/v1/accounts/{accounts['items'][0]['id']}").json()
    assert account["type"] == "autonomous-body"
    assert account["tenders"][0]["id"] == str(tender.id)
    assert account["signals"][0]["signal_type"] == "tender"


def test_unknown_tender_404(as_role) -> None:
    client, _ = as_role("admin")
    assert client.get("/api/v1/tenders/00000000-0000-0000-0000-000000000000").status_code == 404
