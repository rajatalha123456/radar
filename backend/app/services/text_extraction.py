"""Text extraction from PDF and DOCX (KB-08), with Tesseract OCR for scanned PDFs (eng+urd)."""

import io
import logging
import shutil
from dataclasses import dataclass

import pymupdf as fitz
from docx import Document

from app.core.config import get_settings
from app.services.file_service import DOCX_MIME

log = logging.getLogger(__name__)

# A page with fewer characters than this is treated as scanned.
MIN_CHARS_PER_PAGE = 25


@dataclass
class Extracted:
    text: str
    ocr_used: bool = False


def extract_text(data: bytes, mime_type: str, max_pages: int | None = None) -> Extracted:
    """Text of a document. `max_pages` limits PDF pages read (long tender documents)."""
    if mime_type == "application/pdf":
        return _pdf(data, max_pages)
    if mime_type == DOCX_MIME:
        return Extracted(_docx(data))
    if mime_type in ("text/plain", "text/csv"):
        return Extracted(data.decode("utf-8", errors="replace"))
    if mime_type.startswith("image/"):
        return Extracted(_ocr_image(data), ocr_used=True)
    return Extracted("")


def _pdf(data: bytes, max_pages: int | None = None) -> Extracted:
    pages: list[str] = []
    ocr_used = False
    with fitz.open(stream=data, filetype="pdf") as doc:
        for index, page in enumerate(doc):
            if max_pages is not None and index >= max_pages:
                break
            text = page.get_text("text").strip()
            if len(text) < MIN_CHARS_PER_PAGE and ocr_available():
                pix = page.get_pixmap(dpi=300)
                text = _ocr_image(pix.tobytes("png"))
                ocr_used = True
            pages.append(text)
    return Extracted("\n\n".join(p for p in pages if p), ocr_used)


def _docx(data: bytes) -> str:
    doc = Document(io.BytesIO(data))
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def _ocr_image(data: bytes) -> str:
    if not ocr_available():
        log.warning("ocr_unavailable")
        return ""
    import pytesseract
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        return str(pytesseract.image_to_string(img, lang=get_settings().tesseract_langs))
