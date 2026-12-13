"""Analytics (AN-01, AN-02 preview) and CSV export (AN-03).

Every role reads Analytics (Section 4). A CSV export of a list needs Read on that list's own
area (Marketing cannot export proposals, for example); chart data needs Analytics Read.
"""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.api.deps import DB, CurrentUser, require
from app.core.db import utcnow
from app.core.errors import Forbidden
from app.core.permissions import Area, Level, has_permission
from app.models.core import User
from app.schemas.analytics import (
    DigestPreview,
    OutreachSection,
    Overview,
    PeriodOut,
    PipelineSection,
    TenderSection,
)
from app.services import analytics_service, export_service

router = APIRouter(tags=["analytics"])

Reader = Annotated[User, Depends(require(Area.ANALYTICS, Level.R))]
Start = Annotated[date | None, Query(description="First day (Pakistan date); default 90 days ago")]
End = Annotated[date | None, Query(description="Last day, included; default today")]


@router.get("/analytics/overview", response_model=Overview)
def overview(_: Reader, db: DB, start: Start = None, end: End = None) -> Overview:
    period = analytics_service.make_period(start, end)
    return Overview.model_validate(analytics_service.overview(db, period))


@router.get("/analytics/tenders", response_model=TenderSection)
def tenders(_: Reader, db: DB, start: Start = None, end: End = None) -> TenderSection:
    period = analytics_service.make_period(start, end)
    return TenderSection.model_validate(
        {"period": period.as_dict(), "tenders": analytics_service.tenders(db, period)}
    )


@router.get("/analytics/pipeline", response_model=PipelineSection)
def pipeline(_: Reader, db: DB, start: Start = None, end: End = None) -> PipelineSection:
    period = analytics_service.make_period(start, end)
    return PipelineSection.model_validate(
        {
            "period": period.as_dict(),
            "pipeline": analytics_service.pipeline(db, period),
            "proposals": analytics_service.proposals(db, period),
        }
    )


@router.get("/analytics/outreach", response_model=OutreachSection)
def outreach(_: Reader, db: DB, start: Start = None, end: End = None) -> OutreachSection:
    period = analytics_service.make_period(start, end)
    return OutreachSection.model_validate(
        {"period": period.as_dict(), "outreach": analytics_service.outreach(db, period)}
    )


@router.get("/analytics/weekly-digest/preview", response_model=DigestPreview)
def digest_preview(_: Reader, db: DB) -> DigestPreview:
    """AN-02: the text the next Monday digest would carry for last week (nothing is sent)."""
    title, body, week = analytics_service.digest_text(db)
    return DigestPreview(title=title, body=body, week=PeriodOut(**week.as_dict()))


@router.get("/export/entities", response_model=list[str])
def export_entities(_: CurrentUser) -> list[str]:
    return export_service.entities()


@router.get("/export/{entity}.csv", response_class=Response)
def export_csv(
    entity: str,
    user: CurrentUser,
    db: DB,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: Annotated[list[str] | None, Query(max_length=20)] = None,
    created_from: date | None = None,
    created_to: date | None = None,
    start: Start = None,
    end: End = None,
) -> Response:
    """AN-03: one list (same filters as its screen: q, status, created_from/to) or one
    chart's data (`analytics_*`, for the start/end period) as CSV, UTF-8 with BOM."""
    area = export_service.area_for(entity)
    if not has_permission(user.roles, area, Level.R):
        raise Forbidden(f"Requires R on {area.value}")
    filters = export_service.Filters(
        q=q, status=status, created_from=created_from, created_to=created_to
    )
    period = analytics_service.make_period(start, end) if entity in export_service.CHARTS else None
    body = "".join(export_service.export(db, entity, user, filters, period))
    return Response(
        content=body.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{export_service.filename(entity, utcnow())}"'
            ),
            "Cache-Control": "no-store",
        },
    )
