"""Job monitor (CORE-06): jobs, their runs, 'run now' and 'retry'. Admin area."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import func, select

from app.api.deps import DB, Paging, require
from app.core.permissions import Area, Level
from app.models.core import JobRun, User
from app.schemas.common import Page
from app.schemas.system import JobOut, JobRunOut, RunJobIn
from app.services import job_service

router = APIRouter(prefix="/jobs", tags=["jobs"])

Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
Writer = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]


@router.get("", response_model=list[JobOut])
def list_jobs(_: Reader, db: DB) -> list[JobOut]:
    return [JobOut.model_validate(j, from_attributes=True) for j in job_service.job_summaries(db)]


@router.get("/runs", response_model=Page[JobRunOut])
def list_runs(
    _: Reader, db: DB, paging: Paging, job_name: str | None = None, status: str | None = None
) -> Page[JobRunOut]:
    q = select(JobRun)
    if job_name:
        q = q.where(JobRun.job_name == job_name)
    if status:
        q = q.where(JobRun.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(
        q.order_by(JobRun.created_at.desc()).offset(paging.offset).limit(paging.page_size)
    ).all()
    return Page(
        items=[JobRunOut.model_validate(r) for r in rows],
        total=total,
        page=paging.page,
        page_size=paging.page_size,
    )


@router.post("/run", response_model=JobRunOut, status_code=202)
def run_now(body: RunJobIn, _: Writer, db: DB) -> JobRunOut:
    return JobRunOut.model_validate(job_service.start_run(db, body.job_name, trigger="manual"))


@router.post("/{run_id}/retry", response_model=JobRunOut, status_code=202)
def retry(run_id: uuid.UUID, _: Writer, db: DB) -> JobRunOut:
    return JobRunOut.model_validate(job_service.retry_run(db, run_id))
