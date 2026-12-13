"""DOCX documents from templates (AA-04 NDA, AA-06 proposal) and DOCX to PDF.

Templates use docxtpl (Jinja tags inside Word). NovuLabs has not supplied its NDA and proposal
templates yet, so built-in ones are generated in code and clearly marked [TO CONFIRM]. The Admin
uploads the real ones in Admin -> Architect Assist; an uploaded template is checked by rendering
it with sample data before it is accepted.

PDF: LibreOffice headless (in the Docker image) converts the rendered DOCX, so the PDF matches
the Word file. Where LibreOffice is not installed (local development), PyMuPDF writes a plain
PDF with the same content (D-110).
"""

import html
import io
import logging
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

import pymupdf as fitz
from docx import Document
from docx.shared import Pt
from docxtpl import DocxTemplate
from jinja2 import TemplateError
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.core import StoredFile
from app.services import file_service, settings_service

log = logging.getLogger(__name__)

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEMPLATE_KINDS = ("nda", "proposal")
SOFFICE_TIMEOUT = 180


# ------------------------------------------------------------------ built-in templates
def _doc() -> Any:
    doc = Document()
    doc.styles["Normal"].font.name = "Calibri"
    doc.styles["Normal"].font.size = Pt(11)
    return doc


def default_nda_template() -> bytes:
    doc = _doc()
    doc.add_heading("Mutual Non-Disclosure Agreement", level=0)
    doc.add_paragraph(
        "[TO CONFIRM] Built-in sample text. Replace this template with NovuLabs' approved NDA "
        "in Admin -> Architect Assist before sending it to a client."
    )
    doc.add_paragraph(
        "This Agreement is made on {{ date }} between {{ company_name }}, {{ company_address }} "
        '("NovuLabs"), and {{ client_name }}{% if client_city %}, {{ client_city }}{% endif %} '
        '("the Client").'
    )
    doc.add_heading("1. Purpose", level=1)
    doc.add_paragraph(
        "The parties wish to discuss {{ purpose }} and may share confidential information "
        "for that purpose only."
    )
    doc.add_heading("2. Obligations", level=1)
    doc.add_paragraph(
        "Each party keeps the other's confidential information secret, uses it only for the "
        "purpose above and shares it only with staff who need to know it."
    )
    doc.add_heading("3. Term", level=1)
    doc.add_paragraph("This Agreement lasts {{ term_years }} years from the date above.")
    doc.add_heading("4. Law", level=1)
    doc.add_paragraph("This Agreement is governed by the laws of {{ jurisdiction }}.")
    doc.add_heading("Signatures", level=1)
    doc.add_paragraph("For {{ company_name }}: {{ signatory }}")
    doc.add_paragraph(
        "For {{ client_name }}: {{ contact_name }}"
        "{% if contact_title %}, {{ contact_title }}{% endif %}"
        "{% if contact_email %} ({{ contact_email }}){% endif %}"
    )
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def default_proposal_template() -> bytes:
    doc = _doc()
    doc.add_heading("{{ title }}", level=0)
    doc.add_paragraph("Prepared for {{ client_name }} by {{ company_name }}")
    doc.add_paragraph("Version {{ version }} · {{ date }} · Valid for {{ validity_days }} days")
    doc.add_paragraph("{%p for s in sections %}")
    doc.add_heading("{{ s.heading }}", level=1)
    doc.add_paragraph("{%p for para in s.paragraphs %}")
    doc.add_paragraph("{{ para }}")
    doc.add_paragraph("{%p endfor %}")
    doc.add_paragraph("{%p for b in s.bullets %}")
    doc.add_paragraph("{{ b }}", style="List Bullet")
    doc.add_paragraph("{%p endfor %}")
    doc.add_paragraph("{%p endfor %}")
    doc.add_heading("Effort estimate", level=1)
    table = doc.add_table(rows=4, cols=4)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("Role", "Hours", "Rate", "Amount"), strict=True):
        cell.text = text
    table.rows[1].cells[0].text = "{%tr for r in estimate.rows %}"
    for cell, text in zip(
        table.rows[2].cells,
        ("{{ r.role }}", "{{ r.hours }}", "{{ r.rate }}", "{{ r.amount }}"),
        strict=True,
    ):
        cell.text = text
    table.rows[3].cells[0].text = "{%tr endfor %}"
    doc.add_paragraph("Total: {{ estimate.currency }} {{ estimate.total }}")
    doc.add_paragraph("{% if estimate.notes %}{{ estimate.notes }}{% endif %}")
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


DEFAULTS = {"nda": default_nda_template, "proposal": default_proposal_template}

SAMPLE_CONTEXT: dict[str, dict[str, Any]] = {
    "nda": {
        "date": "1 January 2027",
        "company_name": "NovuLabs",
        "company_address": "Islamabad",
        "client_name": "Sample Client",
        "client_city": "Lahore",
        "purpose": "a software project",
        "term_years": 2,
        "jurisdiction": "Pakistan",
        "signatory": "Name, Title",
        "contact_name": "Contact",
        "contact_title": "Manager",
        "contact_email": "contact@example.com",
    },
    "proposal": {
        "title": "Proposal",
        "client_name": "Sample Client",
        "company_name": "NovuLabs",
        "version": 1,
        "date": "1 January 2027",
        "validity_days": 30,
        "sections": [{"heading": "Summary", "paragraphs": ["Text"], "bullets": ["Point"]}],
        "estimate": {
            "rows": [{"role": "Developer", "hours": 10, "rate": "1,000", "amount": "10,000"}],
            "currency": "PKR",
            "total": "10,000",
            "notes": "",
        },
    },
}


# ------------------------------------------------------------------ rendering
def template_bytes(db: Session, kind: str) -> bytes:
    """The Admin's uploaded template if there is one, else the built-in one."""
    cfg = settings_service.get(db, "architect_assist")
    file_id = cfg.get(f"{kind}_template_file_id")
    if file_id:
        stored = db.get(StoredFile, uuid.UUID(str(file_id)))
        if stored is not None:
            return file_service.read_bytes(stored)
        log.warning("template_missing", extra={"kind": kind, "file_id": str(file_id)})
    return DEFAULTS[kind]()


def render(template: bytes, context: dict[str, Any]) -> bytes:
    try:
        tpl = DocxTemplate(io.BytesIO(template))
        tpl.render(context, autoescape=True)
    except (TemplateError, ValueError, KeyError) as exc:
        raise AppError(
            f"The DOCX template could not be filled: {exc}", code="template_error"
        ) from exc
    out = io.BytesIO()
    tpl.save(out)
    return out.getvalue()


def check_template(kind: str, data: bytes) -> None:
    """Reject an uploaded template that does not render with sample values."""
    if kind not in TEMPLATE_KINDS:
        raise AppError(f"Unknown template '{kind}'", code="validation_error")
    try:
        render(data, SAMPLE_CONTEXT[kind])
    except AppError:
        raise
    except Exception as exc:  # a broken Word file raises many different errors
        raise AppError(f"Not a usable DOCX template: {exc}", code="template_error") from exc


# ------------------------------------------------------------------ PDF
def soffice_path() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for candidate in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if os.path.exists(candidate):
            return candidate
    return None


def docx_to_pdf_libreoffice(docx: bytes) -> bytes | None:
    exe = soffice_path()
    if exe is None:
        return None
    with tempfile.TemporaryDirectory(prefix="ndr-pdf-") as tmp:
        src = Path(tmp) / "document.docx"
        src.write_bytes(docx)
        profile = Path(tmp) / "profile"
        cmd = [
            exe,
            f"-env:UserInstallation={profile.as_uri()}",
            "--headless",
            "--convert-to",
            "pdf",
            "--outdir",
            tmp,
            str(src),
        ]
        try:
            subprocess.run(cmd, capture_output=True, timeout=SOFFICE_TIMEOUT, check=True)  # noqa: S603
        except (subprocess.SubprocessError, OSError) as exc:
            log.warning("libreoffice_failed", extra={"error": str(exc)[:300]})
            return None
        out = Path(tmp) / "document.pdf"
        return out.read_bytes() if out.exists() else None


def html_to_pdf(body_html: str) -> bytes:
    """Plain PDF from simple HTML (headings, paragraphs, lists, one table) with PyMuPDF."""
    story = fitz.Story(
        html=body_html, user_css="body { font-family: sans-serif; font-size: 10pt; }"
    )
    out = io.BytesIO()
    writer = fitz.DocumentWriter(out)
    mediabox = fitz.paper_rect("a4")
    where = mediabox + (50, 50, -50, -50)
    more = True
    while more:
        device = writer.begin_page(mediabox)
        more, _ = story.place(where)
        story.draw(device)
        writer.end_page()
    writer.close()
    return out.getvalue()


def proposal_html(context: dict[str, Any]) -> str:
    e = html.escape
    parts = [
        f"<h1>{e(str(context['title']))}</h1>",
        f"<p>Prepared for {e(str(context['client_name']))} by {e(str(context['company_name']))}"
        f"<br/>Version {context['version']} · {e(str(context['date']))}</p>",
    ]
    for s in context["sections"]:
        parts.append(f"<h2>{e(s['heading'])}</h2>")
        parts += [f"<p>{e(p)}</p>" for p in s["paragraphs"]]
        if s["bullets"]:
            parts.append("<ul>" + "".join(f"<li>{e(b)}</li>" for b in s["bullets"]) + "</ul>")
    est = context["estimate"]
    rows = "".join(
        f"<tr><td>{e(str(r['role']))}</td><td>{r['hours']}</td><td>{r['rate']}</td>"
        f"<td>{r['amount']}</td></tr>"
        for r in est["rows"]
    )
    parts.append(
        "<h2>Effort estimate</h2><table border='1' cellpadding='3'>"
        "<tr><th>Role</th><th>Hours</th><th>Rate</th><th>Amount</th></tr>"
        f"{rows}</table><p><b>Total: {e(est['currency'])} {est['total']}</b></p>"
    )
    return "".join(parts)


def proposal_pdf(docx: bytes, context: dict[str, Any]) -> tuple[bytes, str]:
    """(pdf bytes, how it was made: 'libreoffice' or 'pymupdf')."""
    pdf = docx_to_pdf_libreoffice(docx)
    if pdf:
        return pdf, "libreoffice"
    return html_to_pdf(proposal_html(context)), "pymupdf"


def save_docx(db: Session, data: bytes, name: str) -> StoredFile:
    return file_service.save_generated(db, data, name, DOCX_MIME)
