"""Bid pack export (TR-09): a DOCX (summary, compliance checklist, technical proposal outline)
and a ZIP holding that DOCX, the matched company documents and the tender's own documents.

The technical proposal outline is assembled from knowledge-base text blocks (company profile,
methodology, support model, security statement) without an AI call; anything the knowledge
base does not hold is marked [TO CONFIRM] (Section 7 guardrails).
"""

import io
import re
import zipfile
from zoneinfo import ZoneInfo

from docx import Document
from docx.shared import Pt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.core import StoredFile, User
from app.models.kb import KBItem
from app.models.tenders import Tender, TenderFile
from app.services import file_service, tender_service
from app.services.file_service import DOCX_MIME

PKT = ZoneInfo("Asia/Karachi")
OUTLINE = (
    ("Company profile", "company profile"),
    ("Understanding of requirements", None),
    ("Proposed solution and scope", None),
    ("Methodology and work plan", "methodology"),
    ("Team and experience", None),
    ("Support and maintenance model", "support"),
    ("Information security", "security"),
    ("Compliance matrix", None),
)


def _text_block(db: Session, hint: str) -> KBItem | None:
    return db.scalar(
        select(KBItem)
        .where(
            KBItem.type == "text_block",
            KBItem.deleted_at.is_(None),
            KBItem.title.ilike(f"%{hint}%"),
        )
        .limit(1)
    )


def build_docx(db: Session, tender: Tender) -> bytes:
    items = tender_service.checklist(db, tender) or tender_service.generate_checklist(db, tender)
    doc = Document()
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)

    doc.add_heading(f"Bid pack: {tender.title}", level=0)
    summary = doc.add_table(rows=0, cols=2)
    summary.style = "Light Grid Accent 1"
    for label, value in (
        ("Procuring agency", tender.agency_name),
        ("Tender number", tender.external_ref),
        ("Reference", tender.reference_no),
        ("Closing", tender_service._fmt(tender.closing_at) + " PKT" if tender.closing_at else None),
        ("Bid opening", tender_service._fmt(tender.opening_at) if tender.opening_at else None),
        ("Procurement method", tender.method),
        (
            "Bid security",
            f"{tender.currency} {tender.bid_security}"
            if tender.bid_security
            else tender.bid_security_note,
        ),
        ("Tender fee", f"{tender.currency} {tender.tender_fee}" if tender.tender_fee else None),
        ("Source", tender.url),
    ):
        row = summary.add_row().cells
        row[0].text, row[1].text = label, str(value or "-")

    doc.add_heading("Compliance checklist", level=1)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    for cell, title in zip(table.rows[0].cells, ("#", "Item", "Status", "Notes"), strict=True):
        cell.text = title
    for n, item in enumerate(items, start=1):
        kb = db.get(KBItem, item.kb_item_id) if item.kb_item_id else None
        notes = " ".join(filter(None, [f"KB: {kb.title}" if kb else None, item.notes]))
        row = table.add_row().cells
        row[0].text = str(n)
        row[1].text = item.item
        row[2].text = item.status.replace("_", " ")
        row[3].text = notes

    if tender.eligibility:
        doc.add_heading("Eligibility criteria", level=1)
        go = {c.get("criterion"): c for c in (tender.go_no_go or {}).get("criteria", [])}
        for criterion in tender.eligibility:
            status = go.get(criterion, {}).get("status")
            text = f"{criterion} ({status.replace('_', ' ')})" if status else criterion
            doc.add_paragraph(text, style="List Bullet")

    doc.add_heading("Technical proposal outline", level=1)
    doc.add_paragraph(
        "Draft outline for the proposal team. Replace every [TO CONFIRM] before submission."
    )
    for n, (heading, hint) in enumerate(OUTLINE, start=1):
        doc.add_heading(f"{n}. {heading}", level=2)
        block = _text_block(db, hint) if hint else None
        if block is not None and block.body:
            doc.add_paragraph(block.body)
        elif heading == "Understanding of requirements":
            doc.add_paragraph(tender.description or tender.title)
        else:
            doc.add_paragraph("[TO CONFIRM]")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def _slug(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:60] or "tender"


def build_bid_pack(db: Session, tender: Tender, user: User) -> tuple[StoredFile, StoredFile]:
    """Create and store the DOCX and the ZIP; both are linked to the tender as `bid_pack`."""
    docx_bytes = build_docx(db, tender)
    slug = _slug(tender.external_ref or tender.title)
    docx_name = f"bid-pack-{slug}.docx"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(docx_name, docx_bytes)
        used: set[str] = {docx_name}
        for item in tender_service.checklist(db, tender):
            kb = db.get(KBItem, item.kb_item_id) if item.kb_item_id else None
            stored = db.get(StoredFile, kb.file_id) if kb and kb.file_id else None
            if stored is not None:
                _add(zf, used, f"company-documents/{stored.original_name}", stored)
        links = db.scalars(
            select(TenderFile).where(
                TenderFile.tender_id == tender.id, TenderFile.kind != "bid_pack"
            )
        )
        for link in links:
            stored = db.get(StoredFile, link.file_id)
            if stored is not None:
                _add(zf, used, f"tender-documents/{stored.original_name}", stored)

    docx_file = file_service.save_generated(db, docx_bytes, docx_name, DOCX_MIME)
    zip_file = file_service.save_generated(
        db, buf.getvalue(), f"bid-pack-{slug}.zip", "application/zip"
    )
    tender_service.attach_file(db, tender, docx_file, "bid_pack")
    tender_service.attach_file(db, tender, zip_file, "bid_pack")
    tender_service.add_event(
        db, tender, "bid_pack", {"docx": str(docx_file.id), "zip": str(zip_file.id)}, user
    )
    db.commit()
    return docx_file, zip_file


def _add(zf: zipfile.ZipFile, used: set[str], name: str, stored: StoredFile) -> None:
    base, n = name, 1
    while name in used:
        stem, dot, ext = base.rpartition(".")
        name = f"{stem}-{n}.{ext}" if dot else f"{base}-{n}"
        n += 1
    used.add(name)
    try:
        zf.writestr(name, file_service.read_bytes(stored))
    except OSError:
        zf.writestr(name + ".missing.txt", "File content missing from storage.")
