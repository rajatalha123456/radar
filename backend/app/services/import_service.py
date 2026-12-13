"""CSV import of accounts and contacts (AM-02, AM-03) with duplicate detection (AM-10).

Rows that match an existing record exactly (same normalised account name, same contact e-mail)
update the empty fields of that record instead of creating a copy. Rows that only look similar
are created and reported as possible duplicates, to review and merge in the UI.
"""

import csv
import io
import uuid
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.accounts import BUYING_ROLES, CONSENT_STATUSES, TIERS, Account, Contact
from app.models.core import User
from app.services import account_service, contact_service, sector_service

MAX_ROWS = 5000
SIMILARITY = 0.88

ACCOUNT_COLUMNS = {
    "name": ("name", "account", "account name", "company", "organisation", "organization"),
    "type": ("type", "account type"),
    "regulator": ("regulator",),
    "city": ("city",),
    "country": ("country",),
    "website": ("website", "url", "web"),
    "tier": ("tier",),
    "sectors": ("sectors", "sector"),
    "owner_email": ("owner", "owner email", "owner_email"),
    "notes": ("notes",),
}
CONTACT_COLUMNS = {
    "name": ("name", "full name", "contact", "contact name"),
    "account": ("account", "company", "organisation", "organization", "account name"),
    "designation": ("designation", "title", "job title", "position"),
    "buying_role": ("buying role", "buying_role", "role"),
    "email": ("email", "e-mail", "email address"),
    "phone": ("phone", "mobile", "telephone", "phone number"),
    "data_source": ("data source", "data_source", "source"),
    "consent_status": ("consent", "consent status", "consent_status"),
    "do_not_contact": ("do not contact", "do_not_contact", "dnc"),
}


@dataclass
class ImportReport:
    created: int = 0
    updated: int = 0
    skipped: int = 0
    errors: list[dict[str, Any]] = field(default_factory=list)
    possible_duplicates: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "created": self.created,
            "updated": self.updated,
            "skipped": self.skipped,
            "errors": self.errors[:200],
            "possible_duplicates": self.possible_duplicates[:200],
        }


def read_csv(content: bytes) -> list[dict[str, str]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise AppError("The CSV file has no header row", code="invalid_csv")
    rows = []
    for i, row in enumerate(reader):
        if i >= MAX_ROWS:
            raise AppError(f"At most {MAX_ROWS} rows per file", code="invalid_csv")
        rows.append({(k or "").strip().lower(): (v or "").strip() for k, v in row.items()})
    return rows


def _pick(row: dict[str, str], names: tuple[str, ...]) -> str:
    for n in names:
        if row.get(n):
            return row[n]
    return ""


def _map(row: dict[str, str], columns: dict[str, tuple[str, ...]]) -> dict[str, str]:
    return {key: _pick(row, names) for key, names in columns.items()}


def _domain(url: str | None) -> str | None:
    if not url:
        return None
    host = urlparse(url if "//" in url else f"//{url}").hostname or ""
    return host.removeprefix("www.") or None


def similar(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


# ------------------------------------------------------------------ accounts
def import_accounts(db: Session, content: bytes, filename: str, user: User) -> ImportReport:
    rows = read_csv(content)
    report = ImportReport()
    existing = {
        a.normalized_name: a
        for a in db.scalars(select(Account).where(Account.deleted_at.is_(None)))
    }
    by_domain = {d: a for a in existing.values() if (d := _domain(a.website))}
    users = {u.email.lower(): u for u in db.scalars(select(User))}
    sectors = sector_service.by_slug(db)
    sector_names = {s.name.lower(): slug for slug, s in sectors.items()}
    for line, raw in enumerate(rows, start=2):
        row = _map(raw, ACCOUNT_COLUMNS)
        if not row["name"]:
            report.skipped += 1
            report.errors.append({"line": line, "error": "Missing account name"})
            continue
        key = account_service.normalize_name(row["name"])
        type_ = sector_service.resolve_account_type(db, row["type"]) if row["type"] else None
        if row["type"] and type_ is None:
            report.errors.append({"line": line, "error": f"Unknown account type '{row['type']}'"})
        tier = row["tier"].upper()
        slugs = []
        for value in filter(None, (v.strip() for v in row["sectors"].replace(";", ",").split(","))):
            slug = value.lower() if value.lower() in sectors else sector_names.get(value.lower())
            if slug:
                slugs.append(slug)
            else:
                report.errors.append({"line": line, "error": f"Unknown sector '{value}'"})
        owner = users.get(row["owner_email"].lower()) if row["owner_email"] else None
        account = existing.get(key)
        if account is not None:
            changed = _fill_empty(
                account,
                {
                    "regulator": row["regulator"] or None,
                    "city": row["city"] or None,
                    "website": row["website"] or None,
                    "tier": tier if tier in TIERS else None,
                    "owner_id": owner.id if owner else None,
                    "notes": row["notes"] or None,
                },
            )
            if type_ is not None and _is_other(db, account):
                account.account_type_id = type_.id
                changed = True
            if slugs:
                sector_service.add_sectors(db, "account", account.id, slugs, "user")
                changed = True
            report.updated += int(changed)
            report.skipped += int(not changed)
            continue
        account = Account(
            name=row["name"][:300],
            normalized_name=key,
            account_type_id=(type_ or sector_service.account_type_by_slug(db, "other")).id,  # type: ignore[union-attr]
            regulator=row["regulator"] or None,
            city=row["city"] or None,
            country=row["country"] or "Pakistan",
            website=row["website"] or None,
            tier=tier if tier in TIERS else None,
            owner_id=owner.id if owner else user.id,
            notes=row["notes"] or None,
            origin="csv_import",
            created_by=user.id,
        )
        db.add(account)
        db.flush()
        if slugs:
            sector_service.set_sectors(db, "account", account.id, slugs)
        report.created += 1
        dup = _similar_account(account, existing, by_domain)
        if dup is not None:
            report.possible_duplicates.append(
                {
                    "line": line,
                    "id": account.id,
                    "name": account.name,
                    "similar_to": dup.name,
                    "similar_id": dup.id,
                }
            )
        existing[key] = account
        if d := _domain(account.website):
            by_domain.setdefault(d, account)
    db.commit()
    return report


def _is_other(db: Session, account: Account) -> bool:
    other = sector_service.account_type_by_slug(db, "other")
    return account.account_type_id is None or (
        other is not None and account.account_type_id == other.id
    )


def _fill_empty(obj: Any, values: dict[str, Any]) -> bool:
    changed = False
    for k, v in values.items():
        if v is not None and getattr(obj, k) in (None, ""):
            setattr(obj, k, v)
            changed = True
    return changed


def _similar_account(
    account: Account, existing: dict[str, Account], by_domain: dict[str, Account]
) -> Account | None:
    domain = _domain(account.website)
    if domain and domain in by_domain and by_domain[domain].id != account.id:
        return by_domain[domain]
    for key, other in existing.items():
        if other.id != account.id and similar(account.normalized_name, key) >= SIMILARITY:
            return other
    return None


# ------------------------------------------------------------------ contacts
def import_contacts(db: Session, content: bytes, filename: str, user: User) -> ImportReport:
    rows = read_csv(content)
    report = ImportReport()
    default_source = f"csv import: {filename}"[:200]
    for line, raw in enumerate(rows, start=2):
        row = _map(raw, CONTACT_COLUMNS)
        if not row["name"]:
            report.skipped += 1
            report.errors.append({"line": line, "error": "Missing contact name"})
            continue
        account = None
        if row["account"]:
            account = account_service.find_or_create(
                db, row["account"], origin="csv_import", type_slug="other"
            )
        email = contact_service.normalize_email(row["email"])
        role = row["buying_role"].lower().replace(" ", "_")
        consent = row["consent_status"].lower().replace(" ", "_")
        values = {
            "account_id": account.id if account else None,
            "designation": row["designation"] or None,
            "buying_role": role if role in BUYING_ROLES else None,
            "phone": row["phone"] or None,
            "consent_status": consent if consent in CONSENT_STATUSES else None,
        }
        dnc = row["do_not_contact"].lower() in ("1", "yes", "true", "y")
        existing = contact_service.find_by_email(db, email) if email else None
        if existing is not None:
            changed = _fill_empty(existing, values)
            if dnc and not existing.do_not_contact:
                existing.do_not_contact = True
                changed = True
            report.updated += int(changed)
            report.skipped += int(not changed)
            continue
        contact = Contact(
            name=row["name"][:200],
            email=email,
            data_source=(row["data_source"] or default_source)[:200],
            do_not_contact=dnc or consent == "opted_out",
            owner_id=user.id,
            created_by=user.id,
            **{k: v for k, v in values.items() if v is not None},
        )
        db.add(contact)
        db.flush()
        report.created += 1
        dup = _similar_contact(db, contact)
        if dup is not None:
            report.possible_duplicates.append(
                {
                    "line": line,
                    "id": contact.id,
                    "name": contact.name,
                    "similar_to": dup.name,
                    "similar_id": dup.id,
                }
            )
    db.commit()
    return report


def _similar_contact(db: Session, contact: Contact) -> Contact | None:
    q = select(Contact).where(Contact.id != contact.id, Contact.deleted_at.is_(None))
    if contact.account_id:
        q = q.where(Contact.account_id == contact.account_id)
    else:
        q = q.where(Contact.account_id.is_(None))
    name = contact.name.lower()
    for other in db.scalars(q.limit(2000)):
        if similar(name, other.name.lower()) >= SIMILARITY:
            return other
    return None


# ------------------------------------------------------------------ duplicate finder (AM-10)
def account_duplicates(db: Session, limit: int = 100) -> list[dict[str, Any]]:
    """Pairs of live accounts with very similar names or the same website domain."""
    accounts = list(
        db.scalars(select(Account).where(Account.deleted_at.is_(None)).order_by(Account.name))
    )
    pairs: list[dict[str, Any]] = []
    seen: set[tuple[uuid.UUID, uuid.UUID]] = set()
    domains: dict[str, Account] = {}
    for a in accounts:
        d = _domain(a.website)
        if d and d in domains:
            b = domains[d]
            seen.add((b.id, a.id))
            pairs.append(_pair(b, a, "same website", 1.0))
        elif d:
            domains[d] = a
    # Compare names within buckets of the first 4 letters to keep this fast on large tables
    # (a typo later in the first word, "Nationall", still lands in the same bucket).
    buckets: dict[str, list[Account]] = {}
    for a in accounts:
        buckets.setdefault(a.normalized_name[:4], []).append(a)
    for group in buckets.values():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                if (a.id, b.id) in seen or (b.id, a.id) in seen:
                    continue
                score = similar(a.normalized_name, b.normalized_name)
                if score >= SIMILARITY:
                    seen.add((a.id, b.id))
                    pairs.append(_pair(a, b, "similar name", score))
    pairs.sort(key=lambda p: -p["score"])
    return pairs[:limit]


def _pair(a: Any, b: Any, reason: str, score: float) -> dict[str, Any]:
    return {
        "a": {"id": a.id, "name": a.name},
        "b": {"id": b.id, "name": b.name},
        "reason": reason,
        "score": round(score, 3),
    }


def contact_duplicates(db: Session, limit: int = 100) -> list[dict[str, Any]]:
    contacts = list(
        db.scalars(select(Contact).where(Contact.deleted_at.is_(None)).order_by(Contact.name))
    )
    pairs: list[dict[str, Any]] = []
    by_email: dict[str, Contact] = {}
    by_account: dict[uuid.UUID | None, list[Contact]] = {}
    for c in contacts:
        if c.email and c.email in by_email:
            pairs.append(_pair(by_email[c.email], c, "same e-mail", 1.0))
            continue
        if c.email:
            by_email[c.email] = c
        by_account.setdefault(c.account_id, []).append(c)
    for group in by_account.values():
        for i, a in enumerate(group):
            for b in group[i + 1 :]:
                score = similar(a.name.lower(), b.name.lower())
                if score >= SIMILARITY:
                    pairs.append(_pair(a, b, "similar name, same account", score))
    pairs.sort(key=lambda p: -p["score"])
    return pairs[:limit]
