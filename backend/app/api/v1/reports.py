"""Reports: tender AI quality (Phase 1) and knowledge-base coverage by sector (SEC-05)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.api.deps import DB, require
from app.core.permissions import Area, Level
from app.models.core import User
from app.schemas.reports import TenderQualityReport
from app.schemas.signals import CoverageReport
from app.services import report_service

router = APIRouter(prefix="/reports", tags=["reports"])

# Admin screen: same area as the job monitor and AI usage (Admin W, Director R; D-11).
Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]


@router.get("/tender-quality", response_model=TenderQualityReport)
def tender_quality(
    _: Reader, db: DB, limit: Annotated[int, Query(ge=5, le=200)] = 50
) -> TenderQualityReport:
    """Extraction accuracy per field over the latest `limit` AI-extracted tenders, from saved
    corrections, and alert latency over the latest `limit` alerted tenders."""
    return TenderQualityReport.model_validate(report_service.tender_quality(db, limit))


KBReader = Annotated[User, Depends(require(Area.KNOWLEDGE_BASE, Level.R))]


@router.get("/kb-coverage", response_model=CoverageReport)
def kb_coverage(_: KBReader, db: DB) -> CoverageReport:
    """SEC-05: capabilities, case studies and products per active sector, with gaps."""
    return CoverageReport.model_validate(report_service.kb_coverage(db))
