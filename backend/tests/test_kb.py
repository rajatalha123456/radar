"""Knowledge base: create, upload (PDF/DOCX), embeddings, semantic search, roles (KB-01..08)."""

import io
from datetime import date, timedelta

import pymupdf as fitz
import pytest
from docx import Document
from sqlalchemy import func, select

from app.models.kb import KBChunk, KBItem
from app.services import kb_service
from app.services.chunking import chunk_text

AML = {
    "type": "capability",
    "title": "AML transaction monitoring",
    "body": "Transaction monitoring, suspicious transaction reports and goAML reporting "
    "for banks regulated by the State Bank of Pakistan.",
    "sectors": ["banking-fintech"],
    "keywords": ["AML", "goAML"],
}
FHIR = {
    "type": "capability",
    "title": "Hospital integration",
    "body": "HL7 FHIR interoperability for hospital patient records and lab results.",
    "sectors": ["healthcare-pharma"],
}


def make_pdf(text_value: str) -> bytes:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text_value)
    data = doc.tobytes()
    doc.close()
    return data


def make_docx(text_value: str) -> bytes:
    doc = Document()
    doc.add_paragraph(text_value)
    table = doc.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text = "Certification"
    table.rows[0].cells[1].text = "ISO 27001"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_create_item_is_chunked_and_embedded(as_role, client, db, fake_providers) -> None:
    as_role("architect")
    resp = client.post("/api/v1/kb/items", json=AML)
    assert resp.status_code == 201, resp.text
    item = db.get(KBItem, resp.json()["id"])
    assert item.embedding_status == "ok"
    chunks = db.scalars(select(KBChunk).where(KBChunk.kb_item_id == item.id)).all()
    assert len(chunks) == 1 and len(chunks[0].embedding) == 768
    assert "goAML" in chunks[0].text and "Sectors: Banking and Fintech" in chunks[0].text


def test_semantic_search_ranks_relevant_item_first(as_role, client) -> None:
    as_role("admin")
    client.post("/api/v1/kb/items", json=AML)
    client.post("/api/v1/kb/items", json=FHIR)
    resp = client.get("/api/v1/kb/search", params={"q": "goAML suspicious transaction reports"})
    body = resp.json()
    assert body["mode"] == "semantic"
    assert body["hits"][0]["title"] == AML["title"]
    assert body["hits"][0]["chunk_id"].startswith("kb:")
    assert body["hits"][0]["score"] > body["hits"][1]["score"]


def test_search_filters_by_sector(as_role, client) -> None:
    as_role("admin")
    client.post("/api/v1/kb/items", json=AML)
    client.post("/api/v1/kb/items", json=FHIR)
    hits = client.get(
        "/api/v1/kb/search", params={"q": "goAML reporting", "sector": "healthcare-pharma"}
    ).json()["hits"]
    assert [h["title"] for h in hits] == [FHIR["title"]]


def test_keyword_fallback_when_ai_unavailable(as_role, client, fake_providers) -> None:
    as_role("admin")
    client.post("/api/v1/kb/items", json=AML)
    fake_providers["gemini"].is_configured = lambda: False  # type: ignore[method-assign]
    body = client.get("/api/v1/kb/search", params={"q": "goAML"}).json()
    assert body["mode"] == "keyword" and body["note"]
    assert [h["title"] for h in body["hits"]] == [AML["title"]]


def test_upload_pdf_extracts_text_and_is_searchable(as_role, client, db) -> None:
    as_role("bid_coordinator")
    pdf = make_pdf("Experience letter: core banking AML system delivered in 2024.")
    resp = client.post(
        "/api/v1/kb/items/upload",
        files={"file": ("letter.pdf", pdf, "application/pdf")},
        data={
            "type": "company_doc",
            "metadata": '{"title": "Experience letter", "expiry_date": "2030-01-01"}',
        },
    )
    assert resp.status_code == 201, resp.text
    item = resp.json()
    assert "core banking AML system" in item["body"]
    assert item["file_id"] and item["expiry_date"] == "2030-01-01"
    hits = client.get("/api/v1/kb/search", params={"q": "experience letter core banking"}).json()
    assert hits["hits"][0]["item_id"] == item["id"]

    download = client.get(f"/api/v1/files/{item['file_id']}")
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.headers["content-disposition"].startswith("attachment")


def test_upload_docx_extracts_paragraphs_and_tables(as_role, client) -> None:
    as_role("admin")
    docx = make_docx("Security statement: data encrypted at rest.")
    resp = client.post(
        "/api/v1/kb/items/upload",
        files={"file": ("security.docx", docx, "application/octet-stream")},
        data={"type": "text_block"},
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()["body"]
    assert "data encrypted at rest" in body and "Certification | ISO 27001" in body
    assert resp.json()["title"] == "security.docx"


def test_upload_rejects_executables(as_role, client) -> None:
    as_role("admin")
    resp = client.post(
        "/api/v1/kb/items/upload",
        files={"file": ("cv.pdf", b"MZ\x90\x00" + b"\x00" * 200, "application/pdf")},
    )
    assert resp.status_code == 415
    assert resp.json()["error"]["code"] == "unsupported_file_type"


def test_files_need_login(as_role, client) -> None:
    as_role("admin")
    item = client.post(
        "/api/v1/kb/items/upload",
        files={"file": ("a.pdf", make_pdf("hello world document"), "application/pdf")},
    ).json()
    client.post("/api/v1/auth/logout")
    assert client.get(f"/api/v1/files/{item['file_id']}").status_code == 401


def test_update_re_embeds_only_on_content_change(as_role, client, db, fake_providers) -> None:
    as_role("admin")
    item_id = client.post("/api/v1/kb/items", json=AML).json()["id"]
    calls = len(fake_providers["gemini"].embed_calls)
    client.patch(f"/api/v1/kb/items/{item_id}", json={"tags": ["x"]})
    assert len(fake_providers["gemini"].embed_calls) == calls  # tags are not embedded
    client.patch(f"/api/v1/kb/items/{item_id}", json={"body": "Now about ISO 20022 payments."})
    assert len(fake_providers["gemini"].embed_calls) == calls + 1
    chunk = db.scalar(select(KBChunk).where(KBChunk.kb_item_id == item_id))
    assert "ISO 20022" in chunk.text


def test_embedding_redacts_internal_names(as_role, client, fake_providers, make_user) -> None:
    make_user(name="Imran Qureshi")
    as_role("admin")
    client.post(
        "/api/v1/kb/items",
        json={"type": "cv", "title": "CV", "body": "Imran Qureshi, imran@novulabs.net"},
    )
    sent = " ".join(fake_providers["gemini"].embed_calls[-1])
    assert "Imran Qureshi" not in sent and "imran@novulabs.net" not in sent


def test_delete_hides_item_and_removes_chunks(as_role, client, db) -> None:
    as_role("admin")
    item_id = client.post("/api/v1/kb/items", json=AML).json()["id"]
    assert client.delete(f"/api/v1/kb/items/{item_id}").status_code == 204
    assert client.get(f"/api/v1/kb/items/{item_id}").status_code == 404
    assert db.scalar(select(func.count()).select_from(KBChunk)) == 0
    assert client.get("/api/v1/kb/search", params={"q": "goAML"}).json()["hits"] == []


def test_quota_exhausted_marks_waiting_quota(db, redis) -> None:
    from app.services import settings_service

    settings_service.update(
        db,
        {
            "ai": {
                "limits": {"gemini:gemini-embedding-001": {"rpm": 100, "tpm": 1_000_000, "rpd": 1}}
            }
        },
    )
    kb_service.create_item(
        db, {"type": "capability", "title": "Uses the 1 request", "body": "Z"}, None
    )
    with pytest.raises(Exception, match="quota"):
        kb_service.create_item(db, {"type": "capability", "title": "X", "body": "Y"}, None)
    item = db.scalar(select(KBItem).where(KBItem.title == "X"))
    db.refresh(item)
    assert item.embedding_status == "waiting_quota"


def test_item_types_and_fields(as_role, client) -> None:
    as_role("admin")
    product = client.post(
        "/api/v1/kb/items",
        json={
            "type": "product",
            "title": "EduCore",
            "sectors": ["education"],
            "attributes": {"icp": "Schools", "pricing_notes": "Per student", "demo_link": None},
        },
    )
    case = client.post(
        "/api/v1/kb/items",
        json={
            "type": "case_study",
            "title": "Bank AML",
            "is_nda": True,
            "attributes": {"problem": "p", "solution": "s", "results": "r"},
        },
    )
    bad = client.post("/api/v1/kb/items", json={"type": "recipe", "title": "x"})
    dates = client.post(
        "/api/v1/kb/items",
        json={
            "type": "company_doc",
            "title": "d",
            "issue_date": "2026-01-02",
            "expiry_date": "2026-01-01",
        },
    )
    assert product.status_code == case.status_code == 201
    assert case.json()["is_nda"] is True
    assert bad.status_code == dates.status_code == 422
    listed = client.get("/api/v1/kb/items", params={"type": "product"}).json()
    assert listed["total"] == 1


def test_expiring_documents(as_role, client) -> None:
    as_role("admin")
    soon = (date.today() + timedelta(days=10)).isoformat()
    later = (date.today() + timedelta(days=90)).isoformat()
    for title, expiry in (("Soon", soon), ("Later", later)):
        client.post(
            "/api/v1/kb/items", json={"type": "company_doc", "title": title, "expiry_date": expiry}
        )
    titles = [i["title"] for i in client.get("/api/v1/kb/expiring").json()]
    assert titles == ["Soon"]


def test_rate_card_crud(as_role, client) -> None:
    as_role("director")
    created = client.post(
        "/api/v1/kb/rate-card",
        json={"role": "Solution Architect", "rate_pkr": "15000", "rate_usd": "55"},
    )
    assert created.status_code == 201
    rid = created.json()["id"]
    updated = client.patch(
        f"/api/v1/kb/rate-card/{rid}",
        json={"role": "Solution Architect", "rate_pkr": "16000", "rate_usd": "57.5"},
    )
    assert updated.json()["rate_usd"] == "57.50"
    assert (
        client.post(
            "/api/v1/kb/rate-card",
            json={"role": "Solution Architect", "rate_pkr": "1", "rate_usd": "1"},
        ).status_code
        == 409
    )


@pytest.mark.parametrize(
    ("role", "read", "write"),
    [
        ("admin", 200, 201),
        ("director", 200, 201),
        ("architect", 200, 201),
        ("bd_executive", 200, 403),
        ("bid_coordinator", 200, 201),
        ("marketing", 200, 403),
    ],
)
def test_kb_permissions_per_role(as_role, client, role, read, write) -> None:
    as_role(role)
    assert client.get("/api/v1/kb/items").status_code == read
    assert client.get("/api/v1/kb/search", params={"q": "aml"}).status_code == read
    assert client.post("/api/v1/kb/items", json=AML).status_code == write


def test_chunking_long_text_with_overlap() -> None:
    paragraph = "Sentence about AML monitoring. " * 40
    chunks = chunk_text("\n\n".join([paragraph] * 6), max_chars=1000, overlap=100)
    assert len(chunks) > 3 and all(len(c) <= 1000 for c in chunks)
    assert chunk_text("") == []
    assert chunk_text("x" * 2500, max_chars=1000, overlap=0) == ["x" * 1000, "x" * 1000, "x" * 500]
