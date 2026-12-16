"""Pilot support routes (docs/NEXT-STEPS.md): feedback (ENG-03), page views and the usage
report (ENG-04)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse

from app.api.deps import DB, CurrentUser, Paging, require
from app.core.errors import AppError
from app.core.permissions import Area, Level
from app.models.core import User
from app.schemas.pilot import (
    FeedbackOut,
    FeedbackPage,
    FeedbackStatus,
    FeedbackUpdate,
    PageViewIn,
    UsageReport,
)
from app.services import feedback_service, usage_service
from app.services.file_service import absolute_path

router = APIRouter(tags=["pilot"])

# Admin screens: Settings R (Director reads) and W (Admin changes), like the job monitor.
Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
Writer = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]
MAX_SCREENSHOT_READ = feedback_service.SCREENSHOT_MAX_BYTES + 1


@router.post("/feedback", response_model=FeedbackOut, status_code=201)
def send_feedback(
    request: Request,
    user: CurrentUser,
    db: DB,
    text: Annotated[str, Form()],
    page_url: Annotated[str, Form()],
    kind: Annotated[str, Form()] = "problem",
    screenshot: Annotated[UploadFile | None, File()] = None,
) -> FeedbackOut:
    """ENG-03: any logged-in user reports a problem or suggestion from any page."""
    shot = None
    if screenshot is not None and screenshot.filename:
        shot = (screenshot.file.read(MAX_SCREENSHOT_READ), screenshot.filename)
    item = feedback_service.create(
        db,
        user,
        kind=kind,
        text=text,
        page_url=page_url,
        user_agent=request.headers.get("user-agent"),
        screenshot=shot,
    )
    return FeedbackOut.model_validate(feedback_service.as_dict(db, item))


@router.get("/feedback", response_model=FeedbackPage)
def list_feedback(
    _: Reader, db: DB, paging: Paging, status: Annotated[FeedbackStatus | None, Query()] = None
) -> FeedbackPage:
    items, total = feedback_service.list_items(
        db, status=status, offset=paging.offset, limit=paging.page_size
    )
    return FeedbackPage(
        items=[FeedbackOut.model_validate(i) for i in items],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
        counts=feedback_service.counts(db),
    )


@router.patch("/feedback/{feedback_id}", response_model=FeedbackOut)
def update_feedback(feedback_id: uuid.UUID, body: FeedbackUpdate, _: Writer, db: DB) -> FeedbackOut:
    item = feedback_service.update(
        db, feedback_service.get(db, feedback_id), body.model_dump(exclude_unset=True)
    )
    return FeedbackOut.model_validate(feedback_service.as_dict(db, item))


@router.get("/feedback/{feedback_id}/screenshot")
def feedback_screenshot(feedback_id: uuid.UUID, _: Reader, db: DB) -> FileResponse:
    stored = feedback_service.screenshot(db, feedback_service.get(db, feedback_id))
    path = absolute_path(stored)
    if not path.is_file():
        raise AppError("Screenshot missing", code="not_found", status_code=404)
    return FileResponse(
        path,
        media_type=stored.mime_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/usage/views", status_code=204)
def record_view(body: PageViewIn, user: CurrentUser, db: DB) -> None:
    """The app reports each screen a user opens (ENG-04). Bad paths are ignored, not errors."""
    try:
        usage_service.record_view(db, user, body.path)
    except AppError:
        return


@router.get("/reports/usage", response_model=UsageReport)
def usage_report(_: Reader, db: DB, weeks: Annotated[int, Query(ge=1, le=12)] = 6) -> UsageReport:
    """ENG-04: per user and week, logins, active days, screens, tenders reviewed, Go/No-Go
    decisions, inquiries handled and AI corrections."""
    return UsageReport.model_validate(usage_service.report(db, weeks))
