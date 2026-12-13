"""Sector configuration (SEC-01..SEC-04): sectors, sector owners, account types and the sector
tags on tenders, regulatory items, accounts, opportunities, knowledge-base items and sources.

Sectors are data, never code (Section 6.10.1). Slugs are fixed when a sector or account type is
created, because prompts, filters, CSV imports and stored tags refer to them (D-82).
"""

import re
import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, NotFound
from app.models.core import User
from app.models.sectors import (
    SECTOR_ENTITIES,
    SECTOR_SOURCES,
    AccountType,
    EntitySector,
    Sector,
    SectorOwner,
)
from app.services import reference_data
from app.services.text_match import keyword_regex

_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def slugify(name: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", " and ")).strip("-")
    return re.sub(r"-{2,}", "-", text)[:80] or "sector"


# ------------------------------------------------------------------ reference data
def ensure_defaults(db: Session) -> None:
    """Insert the seed sectors and account types that are missing (seed script and tests)."""
    have = set(db.scalars(select(Sector.slug)))
    for s in reference_data.SECTORS:
        if s["slug"] not in have:
            db.add(
                Sector(
                    slug=s["slug"],
                    name=s["name"],
                    description=s["description"],
                    keywords=list(s["keywords"]),  # type: ignore[call-overload]
                )
            )
    have_types = set(db.scalars(select(AccountType.slug)))
    for slug, name in reference_data.ACCOUNT_TYPES:
        if slug not in have_types:
            db.add(AccountType(slug=slug, name=name))
    db.commit()


# ------------------------------------------------------------------ sectors
def list_sectors(db: Session, *, active_only: bool = False) -> list[Sector]:
    q = select(Sector).order_by(Sector.name)
    if active_only:
        q = q.where(Sector.is_active.is_(True))
    return list(db.scalars(q))


def get_sector(db: Session, sector_id: uuid.UUID) -> Sector:
    sector = db.get(Sector, sector_id)
    if sector is None:
        raise NotFound("Sector not found")
    return sector


def by_slug(db: Session, slugs: Iterable[str] | None = None) -> dict[str, Sector]:
    q = select(Sector)
    if slugs is not None:
        q = q.where(Sector.slug.in_(list(slugs)))
    return {s.slug: s for s in db.scalars(q)}


def _clean_keywords(keywords: list[str] | None) -> list[str]:
    seen: set[str] = set()
    out = []
    for k in keywords or []:
        k = k.strip()
        if k and k not in seen:
            seen.add(k)
            out.append(k[:100])
    return out


def create_sector(db: Session, data: dict[str, Any]) -> Sector:
    slug = data.get("slug") or slugify(data["name"])
    if not _SLUG_RE.match(slug):
        raise AppError(
            "Slug may use lower-case letters, digits and dashes", code="validation_error"
        )
    if db.scalar(select(Sector.id).where((Sector.slug == slug) | (Sector.name == data["name"]))):
        raise Conflict("A sector with this name or slug already exists")
    sector = Sector(
        slug=slug,
        name=data["name"].strip(),
        description=data.get("description"),
        keywords=_clean_keywords(data.get("keywords")),
        is_active=data.get("is_active", True),
    )
    db.add(sector)
    db.commit()
    return sector


def update_sector(db: Session, sector: Sector, changes: dict[str, Any]) -> Sector:
    if "name" in changes and changes["name"] != sector.name:
        clash = db.scalar(
            select(Sector.id).where(Sector.name == changes["name"], Sector.id != sector.id)
        )
        if clash:
            raise Conflict("A sector with this name already exists")
        sector.name = changes["name"].strip()
    if "keywords" in changes:
        sector.keywords = _clean_keywords(changes["keywords"])
    for key in ("description", "is_active"):
        if key in changes:
            setattr(sector, key, changes[key])
    db.commit()
    return sector


# ------------------------------------------------------------------ owners (SEC-02)
def owners_of(db: Session, sector: Sector) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .join(SectorOwner, SectorOwner.user_id == User.id)
            .where(SectorOwner.sector_id == sector.id)
            .order_by(User.name)
        )
    )


def owner_counts(db: Session) -> dict[uuid.UUID, list[uuid.UUID]]:
    out: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    for sector_id, user_id in db.execute(select(SectorOwner.sector_id, SectorOwner.user_id)):
        out[sector_id].append(user_id)
    return out


def add_owner(db: Session, sector: Sector, user_id: uuid.UUID) -> list[User]:
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise NotFound("User not found or inactive")
    exists_ = db.scalar(
        select(SectorOwner.id).where(
            SectorOwner.sector_id == sector.id, SectorOwner.user_id == user_id
        )
    )
    if not exists_:
        db.add(SectorOwner(sector_id=sector.id, user_id=user_id))
        db.commit()
    return owners_of(db, sector)


def remove_owner(db: Session, sector: Sector, user_id: uuid.UUID) -> list[User]:
    db.execute(
        delete(SectorOwner).where(
            SectorOwner.sector_id == sector.id, SectorOwner.user_id == user_id
        )
    )
    db.commit()
    return owners_of(db, sector)


def recipients(db: Session, slugs: Sequence[str]) -> list[User]:
    """SEC-02: owners of any of these sectors; if none, every Director and BD Executive."""
    if slugs:
        users = list(
            db.scalars(
                select(User)
                .join(SectorOwner, SectorOwner.user_id == User.id)
                .join(Sector, Sector.id == SectorOwner.sector_id)
                .where(Sector.slug.in_(list(slugs)), User.is_active.is_(True))
                .order_by(User.email)
                .distinct()
            )
        )
        if users:
            return users
    from app.services import notification_service

    return notification_service.users_with_roles(db, "director", "bd_executive")


# ------------------------------------------------------------------ account types (SEC-03)
def list_account_types(db: Session, *, active_only: bool = False) -> list[AccountType]:
    q = select(AccountType).order_by(AccountType.name)
    if active_only:
        q = q.where(AccountType.is_active.is_(True))
    return list(db.scalars(q))


def account_type_by_slug(db: Session, slug: str | None) -> AccountType | None:
    if not slug:
        return None
    return db.scalar(select(AccountType).where(AccountType.slug == slug))


def account_types_by_id(db: Session) -> dict[uuid.UUID, AccountType]:
    return {t.id: t for t in db.scalars(select(AccountType))}


def resolve_account_type(db: Session, value: str | None) -> AccountType | None:
    """Match a slug or a name (case-insensitive), e.g. from a CSV file."""
    if not value:
        return None
    key = value.strip().lower()
    for t in db.scalars(select(AccountType)):
        if key in (t.slug, t.name.lower(), t.slug.replace("-", " ")):
            return t
    return None


def create_account_type(db: Session, data: dict[str, Any]) -> AccountType:
    slug = data.get("slug") or slugify(data["name"])
    if not _SLUG_RE.match(slug):
        raise AppError(
            "Slug may use lower-case letters, digits and dashes", code="validation_error"
        )
    clash = db.scalar(
        select(AccountType.id).where(
            (AccountType.slug == slug) | (AccountType.name == data["name"])
        )
    )
    if clash:
        raise Conflict("An account type with this name or slug already exists")
    item = AccountType(slug=slug, name=data["name"].strip(), is_active=data.get("is_active", True))
    db.add(item)
    db.commit()
    return item


def update_account_type(db: Session, item: AccountType, changes: dict[str, Any]) -> AccountType:
    if "name" in changes and changes["name"] != item.name:
        clash = db.scalar(
            select(AccountType.id).where(
                AccountType.name == changes["name"], AccountType.id != item.id
            )
        )
        if clash:
            raise Conflict("An account type with this name already exists")
        item.name = changes["name"].strip()
    if "is_active" in changes:
        item.is_active = changes["is_active"]
    db.commit()
    return item


# ------------------------------------------------------------------ sector tags (SEC-04)
def _check_entity(entity_type: str) -> None:
    if entity_type not in SECTOR_ENTITIES:
        raise ValueError(f"Entity type '{entity_type}' does not carry sectors")


def sectors_map(
    db: Session, entity_type: str, ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    _check_entity(entity_type)
    ids = list(ids)
    out: dict[uuid.UUID, list[str]] = {i: [] for i in ids}
    if not ids:
        return out
    rows = db.execute(
        select(EntitySector.entity_id, Sector.slug)
        .join(Sector, Sector.id == EntitySector.sector_id)
        .where(EntitySector.entity_type == entity_type, EntitySector.entity_id.in_(ids))
        .order_by(Sector.name)
    )
    for entity_id, slug in rows:
        out.setdefault(entity_id, []).append(slug)
    return out


def get_sectors(db: Session, entity_type: str, entity_id: uuid.UUID) -> list[str]:
    return sectors_map(db, entity_type, [entity_id])[entity_id]


def get_sector_tags(db: Session, entity_type: str, entity_id: uuid.UUID) -> list[dict[str, str]]:
    """Slug, name and how the tag was made (ai / keyword / source / user)."""
    rows = db.execute(
        select(Sector.slug, Sector.name, EntitySector.source)
        .join(Sector, Sector.id == EntitySector.sector_id)
        .where(EntitySector.entity_type == entity_type, EntitySector.entity_id == entity_id)
        .order_by(Sector.name)
    )
    return [{"slug": s, "name": n, "source": src} for s, n, src in rows]


def attach(db: Session, entity_type: str, objs: Sequence[Any]) -> None:
    """Set a plain `sectors` attribute (list of slugs) on each object for the API schemas."""
    found = sectors_map(db, entity_type, [o.id for o in objs])
    for o in objs:
        o.sectors = found.get(o.id, [])


def _validated(db: Session, slugs: Iterable[str], *, strict: bool) -> dict[str, Sector]:
    wanted = [s for s in dict.fromkeys(slugs) if s]
    found = by_slug(db, wanted)
    unknown = [s for s in wanted if s not in found]
    if unknown and strict:
        raise AppError(f"Unknown sector(s): {', '.join(unknown)}", code="unknown_sector")
    return found


def set_sectors(
    db: Session, entity_type: str, entity_id: uuid.UUID, slugs: Iterable[str]
) -> list[str]:
    """A person sets the sectors: they replace every tag and are marked `user` (SEC-04)."""
    _check_entity(entity_type)
    found = _validated(db, slugs, strict=True)
    db.execute(
        delete(EntitySector).where(
            EntitySector.entity_type == entity_type, EntitySector.entity_id == entity_id
        )
    )
    for sector in found.values():
        db.add(
            EntitySector(
                entity_type=entity_type, entity_id=entity_id, sector_id=sector.id, source="user"
            )
        )
    db.flush()
    return sorted(found)


def add_sectors(
    db: Session, entity_type: str, entity_id: uuid.UUID, slugs: Iterable[str], source: str
) -> list[str]:
    """Machine tags (ai / keyword / source) are added next to existing ones, never replacing a
    person's choice. Unknown slugs (an AI guess) are ignored. Returns the slugs added."""
    _check_entity(entity_type)
    if source not in SECTOR_SOURCES:
        raise ValueError(f"Unknown sector tag source '{source}'")
    found = _validated(db, slugs, strict=False)
    if not found:
        return []
    have = set(
        db.scalars(
            select(EntitySector.sector_id).where(
                EntitySector.entity_type == entity_type, EntitySector.entity_id == entity_id
            )
        )
    )
    added = []
    for slug, sector in found.items():
        if sector.id not in have:
            db.add(
                EntitySector(
                    entity_type=entity_type,
                    entity_id=entity_id,
                    sector_id=sector.id,
                    source=source,
                )
            )
            added.append(slug)
    db.flush()
    return added


def has_user_tags(db: Session, entity_type: str, entity_id: uuid.UUID) -> bool:
    return bool(
        db.scalar(
            select(EntitySector.id).where(
                EntitySector.entity_type == entity_type,
                EntitySector.entity_id == entity_id,
                EntitySector.source == "user",
            )
        )
    )


def move_tags(db: Session, entity_type: str, from_id: uuid.UUID, to_id: uuid.UUID) -> None:
    """Merging records (AM-10): the target gets the sectors of the merged record."""
    tags = list(
        db.scalars(
            select(EntitySector).where(
                EntitySector.entity_type == entity_type, EntitySector.entity_id == from_id
            )
        )
    )
    have = set(
        db.scalars(
            select(EntitySector.sector_id).where(
                EntitySector.entity_type == entity_type, EntitySector.entity_id == to_id
            )
        )
    )
    for tag in tags:
        if tag.sector_id in have:
            db.delete(tag)
        else:
            tag.entity_id = to_id
    db.flush()


def delete_tags(db: Session, entity_type: str, entity_id: uuid.UUID) -> None:
    db.execute(
        delete(EntitySector).where(
            EntitySector.entity_type == entity_type, EntitySector.entity_id == entity_id
        )
    )


def has_sector(entity_type: str, id_column: Any, slug: str) -> ColumnElement[bool]:
    """WHERE clause: the record is tagged with this sector (list filters)."""
    return exists().where(
        EntitySector.entity_type == entity_type,
        EntitySector.entity_id == id_column,
        EntitySector.sector_id == select(Sector.id).where(Sector.slug == slug).scalar_subquery(),
    )


# ------------------------------------------------------------------ free keyword tagger
def match_sectors(db: Session, text: str) -> list[str]:
    """Active sectors whose keywords appear in the text (whole words; D-51 case rule)."""
    if not text.strip():
        return []
    out = []
    for sector in list_sectors(db, active_only=True):
        pattern = keyword_regex(list(sector.keywords or []))
        if pattern is not None and pattern.search(text):
            out.append(sector.slug)
    return out


# ------------------------------------------------------------------ prompt context
def prompt_sector_list(db: Session) -> str:
    """The sector list given to AI prompts (RW-09, Section 7): one 'slug: name' per line."""
    lines = [
        f"- {s.slug}: {s.name}" + (f" ({s.description})" if s.description else "")
        for s in list_sectors(db, active_only=True)
    ]
    return "\n".join(lines) or "- other: Other"


def prompt_account_type_list(db: Session) -> str:
    lines = [f"- {t.slug}: {t.name}" for t in list_account_types(db, active_only=True)]
    return "\n".join(lines) or "- other: Other"
