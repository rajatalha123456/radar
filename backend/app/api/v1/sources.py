"""Source registry API (TR-01, TR-14): Admin writes, Director reads (Settings area)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import DB, require
from app.core.permissions import Area, Level
from app.models.core import Source, User
from app.schemas.system import JobRunOut
from app.schemas.tenders import AdapterOut, SourceCreate, SourceOut, SourceUpdate
from app.services import sector_service, source_service

router = APIRouter(prefix="/sources", tags=["sources"])

Reader = Annotated[User, Depends(require(Area.SETTINGS, Level.R))]
Writer = Annotated[User, Depends(require(Area.SETTINGS, Level.W))]


def _out(db: DB, source: Source) -> SourceOut:
    out = SourceOut.model_validate(source)
    out.health = source_service.health(source)
    out.sectors = sector_service.get_sectors(db, "source", source.id)
    return out


@router.get("/adapters", response_model=list[AdapterOut])
def adapters(_: Reader) -> list[AdapterOut]:
    return [AdapterOut(**a) for a in source_service.adapter_catalog()]


@router.get("", response_model=list[SourceOut])
def list_sources(_: Reader, db: DB, module: str | None = None) -> list[SourceOut]:
    return [_out(db, s) for s in source_service.list_sources(db, module)]


@router.post("", response_model=SourceOut, status_code=201)
def create_source(body: SourceCreate, _: Writer, db: DB) -> SourceOut:
    data = body.model_dump()
    data["base_url"] = str(body.base_url).rstrip("/")
    return _out(db, source_service.create_source(db, data))


@router.get("/{source_id}", response_model=SourceOut)
def get_source(source_id: uuid.UUID, _: Reader, db: DB) -> SourceOut:
    return _out(db, source_service.get_source(db, source_id))


@router.patch("/{source_id}", response_model=SourceOut)
def update_source(source_id: uuid.UUID, body: SourceUpdate, _: Writer, db: DB) -> SourceOut:
    changes = body.model_dump(exclude_unset=True)
    if "base_url" in changes and changes["base_url"] is not None:
        changes["base_url"] = str(changes["base_url"]).rstrip("/")
    source = source_service.get_source(db, source_id)
    return _out(db, source_service.update_source(db, source, changes))


@router.post("/{source_id}/run", response_model=JobRunOut, status_code=202)
def run_source(source_id: uuid.UUID, _: Writer, db: DB) -> JobRunOut:
    """Crawl now (a `tender_crawl`, `regulatory_crawl` or `account_list_import` run)."""
    source = source_service.get_source(db, source_id)
    return JobRunOut.model_validate(source_service.run_now(db, source))
