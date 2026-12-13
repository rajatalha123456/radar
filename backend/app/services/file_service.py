"""File storage on a local volume with safe handling (CORE-08, NFR-03).

Uploaded files are never executed: they are stored under a random name with no extension,
their real type is detected from the bytes (not the client's claim) against an allow-list,
and they are served only to logged-in users as downloads with `nosniff`.
"""

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

import filetype
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.core import StoredFile

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ALLOWED_MIME = {
    "application/pdf",
    DOCX_MIME,
    "image/png",
    "image/jpeg",
    "text/plain",
    "text/csv",
}


@dataclass
class Detected:
    mime: str
    extension: str


def detect_type(data: bytes, filename: str) -> Detected:
    kind = filetype.guess(data[:8192])
    name = filename.lower()
    if kind is not None:
        mime = kind.mime
        # DOCX is a ZIP container; accept it only with a Word part inside.
        if mime in ("application/zip", DOCX_MIME) and b"word/" in data[:200_000]:
            return Detected(DOCX_MIME, "docx")
        if mime in ALLOWED_MIME:
            return Detected(mime, kind.extension)
        raise AppError(
            f"File type '{mime}' is not allowed", code="unsupported_file_type", status_code=415
        )
    # No magic bytes: accept only valid UTF-8 text.
    try:
        data[:200_000].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise AppError(
            "Unrecognised binary file type", code="unsupported_file_type", status_code=415
        ) from exc
    if name.endswith(".csv"):
        return Detected("text/csv", "csv")
    return Detected("text/plain", "txt")


# Call recordings (AA-05). Accepted only by the meeting recording upload, never by the generic
# upload: they are read by ffmpeg / Whisper, never opened or served inline.
AUDIO_MIME = {
    "audio/aac",
    "audio/mpeg",
    "audio/mp4",
    "audio/ogg",
    "audio/x-flac",
    "audio/x-wav",
    "audio/amr",
    "video/3gpp",
    "video/mp4",
    "video/x-m4v",
    "video/x-matroska",
    "video/quicktime",
    "video/webm",
}


def detect_audio(data: bytes) -> Detected:
    kind = filetype.guess(data[:8192])
    if kind is None or kind.mime not in AUDIO_MIME:
        raise AppError(
            "Upload an audio or video recording (MP3, M4A, WAV, OGG, FLAC, AMR, MP4, WebM, MKV)",
            code="unsupported_file_type",
            status_code=415,
        )
    return Detected(kind.mime, kind.extension)


def save_audio(db: Session, data: bytes, filename: str) -> StoredFile:
    limit = get_settings().max_audio_mb
    if len(data) == 0:
        raise AppError("Empty file", code="empty_file")
    if len(data) > limit * 1024 * 1024:
        raise AppError(f"Recording larger than {limit} MB", code="file_too_large", status_code=413)
    detected = detect_audio(data)
    return save_generated(db, data, filename, detected.mime)


def safe_name(filename: str) -> str:
    cleaned = "".join(c for c in Path(filename).name if c.isprintable() and c not in '\\/:*?"<>|')
    return cleaned[:200] or "file"


def save_upload(db: Session, data: bytes, filename: str) -> StoredFile:
    settings = get_settings()
    if len(data) == 0:
        raise AppError("Empty file", code="empty_file")
    if len(data) > settings.max_upload_mb * 1024 * 1024:
        raise AppError(
            f"File larger than {settings.max_upload_mb} MB", code="file_too_large", status_code=413
        )
    detected = detect_type(data, filename)
    sha = hashlib.sha256(data).hexdigest()
    rel = Path(sha[:2]) / f"{uuid.uuid4().hex}.bin"
    target = settings.file_storage_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    stored = StoredFile(
        storage_path=rel.as_posix(),
        original_name=safe_name(filename),
        mime_type=detected.mime,
        size=len(data),
        sha256=sha,
    )
    db.add(stored)
    db.flush()
    return stored


def save_generated(db: Session, data: bytes, filename: str, mime_type: str) -> StoredFile:
    """Store a file the system produced itself (bid pack ZIP / DOCX), bypassing the upload
    allow-list. Never use this for bytes that came from a user or a website."""
    sha = hashlib.sha256(data).hexdigest()
    rel = Path(sha[:2]) / f"{uuid.uuid4().hex}.bin"
    target = get_settings().file_storage_dir / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    stored = StoredFile(
        storage_path=rel.as_posix(),
        original_name=safe_name(filename),
        mime_type=mime_type,
        size=len(data),
        sha256=sha,
    )
    db.add(stored)
    db.flush()
    return stored


def read_bytes(stored: StoredFile) -> bytes:
    return absolute_path(stored).read_bytes()


def absolute_path(stored: StoredFile) -> Path:
    base = get_settings().file_storage_dir.resolve()
    path = (base / stored.storage_path).resolve()
    if base not in path.parents:
        raise AppError("Invalid storage path", code="invalid_path", status_code=400)
    return path
