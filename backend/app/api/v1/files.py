"""File download (CORE-08): logged-in users only, always as an attachment with nosniff."""

import uuid
from urllib.parse import quote

from fastapi import APIRouter
from fastapi.responses import FileResponse
from sqlalchemy import or_, select

from app.api.deps import DB, CurrentUser
from app.core.errors import Forbidden, NotFound
from app.core.permissions import Area, Level, has_permission
from app.models.assist import Meeting, Nda, ProposalVersion
from app.models.core import StoredFile
from app.services import feedback_service
from app.services.file_service import absolute_path


def _assist_file(db: DB, file_id: uuid.UUID) -> bool:
    """Call recordings, NDAs and proposals need Architect Assist access (Section 4)."""
    checks = (
        select(Meeting.id).where(Meeting.recording_file_id == file_id),
        select(Nda.id).where(or_(Nda.file_id == file_id, Nda.signed_file_id == file_id)),
        select(ProposalVersion.id).where(
            or_(ProposalVersion.docx_file_id == file_id, ProposalVersion.pdf_file_id == file_id)
        ),
    )
    return any(db.scalar(q.limit(1)) for q in checks)


router = APIRouter(prefix="/files", tags=["files"])


@router.get("/{file_id}")
def download(file_id: uuid.UUID, user: CurrentUser, db: DB) -> FileResponse:
    # Tender documents, KB files and imports: every staff role reads these areas; a logged-in
    # user without any role gets nothing, not even "not found" (Phase 5 security review).
    if not has_permission(user.roles, Area.KNOWLEDGE_BASE, Level.R):
        raise Forbidden("Requires a role")
    stored = db.get(StoredFile, file_id)
    if stored is None:
        raise NotFound("File not found")
    if feedback_service.is_screenshot(db, file_id) and not has_permission(
        user.roles, Area.SETTINGS, Level.R
    ):
        raise Forbidden("Requires R on settings")
    if _assist_file(db, file_id) and not has_permission(user.roles, Area.ARCHITECT_ASSIST, Level.R):
        raise Forbidden("Requires R on architect_assist")
    path = absolute_path(stored)
    if not path.is_file():
        raise NotFound("File content missing")
    return FileResponse(
        path,
        media_type=stored.mime_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(stored.original_name)}",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )
