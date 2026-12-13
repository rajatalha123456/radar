"""Product Lane catalogue and lead lists (PL-01, PL-02, PL-07).

The catalogue is the knowledge base: every KB item of type `product` is a product. Its ideal
customer profile (ICP) is kept on the item, in `attributes["icp"]`:
{"sectors": [...], "account_types": [...], "cities": [...], "keywords": [...], "notes": "..."}.

Lead lists come from four places: a CSV file, a directory source (public account lists with
`config.product_kb_id` set), the Signals inbox (SG-06) and manual entry.
"""

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.db import utcnow
from app.core.errors import AppError, Conflict, NotFound
from app.models.accounts import Account, Contact, ProductLead
from app.models.core import Source, User
from app.models.kb import KBItem
from app.services import account_service, contact_service, sector_service
from app.services.import_service import ImportReport, _map, read_csv

LEAD_STATUSES = ("new", "qualified", "contacted", "replied", "won", "lost", "dropped")
LEAD_SOURCES = ("manual", "csv", "directory", "signal")
# PL-07: demo tracking, in order.
DEMO_STATUSES = ("none", "booked", "held", "trial", "converted", "no_show", "lost")
DEMO_ORDER = ("none", "booked", "held", "trial", "converted")
ICP_KEYS = ("sectors", "account_types", "cities", "keywords")

LEAD_COLUMNS = {
    "account": ("account", "company", "organisation", "organization", "name", "account name"),
    "website": ("website", "url", "web"),
    "city": ("city",),
    "contact": ("contact", "contact name", "full name", "person"),
    "designation": ("designation", "title", "job title", "position"),
    "email": ("email", "e-mail", "email address"),
    "phone": ("phone", "mobile", "telephone"),
    "notes": ("notes", "note"),
}


# ------------------------------------------------------------------ catalogue (PL-01)
def get_product(db: Session, product_id: uuid.UUID) -> KBItem:
    item = db.get(KBItem, product_id)
    if item is None or item.deleted_at is not None or item.type != "product":
        raise NotFound("Product not found in the knowledge base")
    return item


def icp(item: KBItem) -> dict[str, Any]:
    raw = (item.attributes or {}).get("icp") or {}
    if not isinstance(raw, dict):
        # KB attributes are free-form: an ICP typed as plain text is kept as the notes.
        raw = {"notes": str(raw) if isinstance(raw, str) else ""}
    out: dict[str, Any] = {}
    for key in ICP_KEYS:
        values = raw.get(key) or []
        if isinstance(values, str):
            values = [v.strip() for v in values.split(",") if v.strip()]
        out[key] = [str(v) for v in values] if isinstance(values, list) else []
    out["notes"] = str(raw.get("notes") or "")
    return out


def set_icp(db: Session, item: KBItem, data: dict[str, Any]) -> KBItem:
    clean: dict[str, Any] = {}
    for key in ICP_KEYS:
        values = [str(v).strip() for v in data.get(key) or [] if str(v).strip()]
        clean[key] = list(dict.fromkeys(values))[:50]
    clean["notes"] = str(data.get("notes") or "")[:2000]
    attributes = dict(item.attributes or {})
    attributes["icp"] = clean
    item.attributes = attributes
    db.commit()
    return item


def catalogue(db: Session) -> list[dict[str, Any]]:
    items = list(
        db.scalars(
            select(KBItem)
            .where(KBItem.type == "product", KBItem.deleted_at.is_(None))
            .order_by(KBItem.title)
        )
    )
    counts = dict(
        db.execute(
            select(ProductLead.product_kb_id, func.count())
            .where(ProductLead.product_kb_id.in_([i.id for i in items]))
            .group_by(ProductLead.product_kb_id)
        ).all()
    )
    return [
        {
            "id": i.id,
            "title": i.title,
            "summary": (i.body or "")[:400],
            "sectors": sector_service.get_sectors(db, "kb_item", i.id),
            "icp": icp(i),
            "lead_count": counts.get(i.id, 0),
        }
        for i in items
    ]


# ------------------------------------------------------------------ leads (PL-02)
def get_lead(db: Session, lead_id: uuid.UUID) -> ProductLead:
    lead = db.get(ProductLead, lead_id)
    if lead is None:
        raise NotFound("Lead not found")
    return lead


def fit_score(db: Session, product: KBItem, account: Account) -> int | None:
    """Rule-based fit (PL-03): share of ICP rules the account matches, 0..100."""
    profile = icp(product)
    checks: list[bool] = []
    if profile["sectors"]:
        have = set(sector_service.get_sectors(db, "account", account.id))
        checks.append(bool(have & set(profile["sectors"])))
    if profile["account_types"]:
        slug = account_type_slug(db, account)
        checks.append(slug in profile["account_types"])
    if profile["cities"]:
        city = (account.city or "").strip().lower()
        checks.append(city in {c.lower() for c in profile["cities"]})
    if profile["keywords"]:
        text = " ".join(
            [account.name, account.notes or "", str(account_enrichment(db, account) or "")]
        ).lower()
        checks.append(any(k.lower() in text for k in profile["keywords"]))
    if not checks:
        return None
    return round(100 * sum(checks) / len(checks))


def account_type_slug(db: Session, account: Account) -> str | None:
    from app.models.sectors import AccountType

    if account.account_type_id is None:
        return None
    t = db.get(AccountType, account.account_type_id)
    return t.slug if t else None


def account_enrichment(db: Session, account: Account) -> str:
    rows = db.scalars(
        select(ProductLead.enrichment).where(
            ProductLead.account_id == account.id, ProductLead.enrichment.is_not(None)
        )
    )
    return " ".join(str((r or {}).get("description") or "") for r in rows)


def add_lead(
    db: Session,
    product: KBItem,
    account: Account,
    *,
    source: str = "manual",
    contact: Contact | None = None,
    notes: str | None = None,
    commit: bool = True,
) -> tuple[ProductLead, bool]:
    """Returns (lead, created). An existing lead on the same product is reused."""
    lead = db.scalar(
        select(ProductLead).where(
            ProductLead.product_kb_id == product.id, ProductLead.account_id == account.id
        )
    )
    created = lead is None
    if lead is None:
        lead = ProductLead(
            product_kb_id=product.id, account_id=account.id, source=source, notes=notes
        )
        db.add(lead)
        db.flush()
        lead.fit_score = fit_score(db, product, account)
    if contact is not None and lead.contact_id is None:
        lead.contact_id = contact.id
    if commit:
        db.commit()
    return lead, created


def create_lead(db: Session, data: dict[str, Any], user: User) -> ProductLead:
    product = get_product(db, data["product_kb_id"])
    account = db.get(Account, data["account_id"])
    if account is None or account.deleted_at is not None:
        raise AppError("Account not found", code="validation_error")
    contact = None
    if data.get("contact_id"):
        contact = contact_service.get_contact(db, data["contact_id"])
        if contact.account_id != account.id:
            raise AppError("The contact does not belong to this account", code="validation_error")
    lead, created = add_lead(db, product, account, contact=contact, notes=data.get("notes"))
    if not created:
        raise Conflict(f"{account.name} is already on the {product.title} list")
    return lead


LEAD_EDITABLE = ("status", "contact_id", "notes", "fit_score")


def update_lead(db: Session, lead: ProductLead, changes: dict[str, Any]) -> ProductLead:
    if changes.get("status") and changes["status"] not in LEAD_STATUSES:
        raise AppError(f"Unknown status '{changes['status']}'", code="validation_error")
    if changes.get("contact_id"):
        contact = contact_service.get_contact(db, changes["contact_id"])
        if contact.account_id != lead.account_id:
            raise AppError("The contact does not belong to this account", code="validation_error")
    for key in LEAD_EDITABLE:
        if key in changes and changes[key] is not None:
            setattr(lead, key, changes[key])
    db.commit()
    return lead


def set_demo(
    db: Session, lead: ProductLead, status: str, user: User, note: str | None = None
) -> ProductLead:
    """PL-07: booked -> held -> trial -> converted (no_show and lost close it)."""
    if status not in DEMO_STATUSES:
        raise AppError(f"Unknown demo status '{status}'", code="validation_error")
    current = lead.demo_status or "none"
    if (
        status in DEMO_ORDER
        and current in DEMO_ORDER
        and DEMO_ORDER.index(status) < DEMO_ORDER.index(current)
    ):
        raise AppError(
            f"The demo is already '{current}'; it cannot go back to '{status}'",
            code="invalid_transition",
        )
    if status == current:
        return lead
    history = list(lead.demo_history or [])
    history.append(
        {
            "status": status,
            "at": utcnow().isoformat(),
            "by": str(user.id),
            "by_name": user.name,
            "note": (note or "")[:500] or None,
        }
    )
    lead.demo_history = history
    lead.demo_status = status
    if status == "converted":
        lead.status = "won"
    db.commit()
    return lead


def import_leads(
    db: Session, product: KBItem, content: bytes, filename: str, user: User
) -> ImportReport:
    """PL-02: a CSV of companies (and optionally one contact each) onto a product's list."""
    rows = read_csv(content)
    report = ImportReport()
    source_label = f"csv import: {filename}"[:200]
    for line, raw in enumerate(rows, start=2):
        row = _map(raw, LEAD_COLUMNS)
        if not row["account"]:
            report.skipped += 1
            report.errors.append({"line": line, "error": "Missing company name"})
            continue
        account = account_service.find_or_create(
            db, row["account"], city=row["city"] or None, origin="csv_import", type_slug="other"
        )
        if row["website"] and not account.website:
            account.website = row["website"][:300]
        contact = None
        email = contact_service.normalize_email(row["email"])
        if email:
            contact = contact_service.find_by_email(db, email)
            if contact is None:
                contact = Contact(
                    name=(row["contact"] or email.split("@")[0])[:200],
                    email=email,
                    designation=row["designation"] or None,
                    phone=row["phone"] or None,
                    account_id=account.id,
                    data_source=source_label,
                    owner_id=user.id,
                    created_by=user.id,
                )
                db.add(contact)
                db.flush()
            elif contact.account_id is None:
                contact.account_id = account.id
            if contact.account_id != account.id:
                contact = None  # the address belongs to another company: do not mix them
        _, created = add_lead(
            db,
            product,
            account,
            source="csv",
            contact=contact,
            notes=row["notes"] or None,
            commit=False,
        )
        if created:
            report.created += 1
        else:
            report.updated += 1
    db.commit()
    return report


# ------------------------------------------------------------------ directory sources
def directory_product_id(db: Session, source: Source) -> uuid.UUID | None:
    raw = (source.config or {}).get("product_kb_id")
    if not raw:
        return None
    try:
        product = db.get(KBItem, uuid.UUID(str(raw)))
    except ValueError:
        return None
    if product is None or product.deleted_at is not None or product.type != "product":
        return None
    return product.id


def add_directory_lead(db: Session, product_id: uuid.UUID, account: Account) -> None:
    product = db.get(KBItem, product_id)
    if product is not None:
        add_lead(db, product, account, source="directory", commit=False)


# ------------------------------------------------------------------ listing
def lead_rows(db: Session, leads: list[ProductLead]) -> list[dict[str, Any]]:
    from app.models.outreach import Enrollment

    accounts = {
        a.id: a
        for a in db.scalars(select(Account).where(Account.id.in_({x.account_id for x in leads})))
    }
    contact_ids = {x.contact_id for x in leads if x.contact_id}
    contacts = {c.id: c for c in db.scalars(select(Contact).where(Contact.id.in_(contact_ids)))}
    products = {
        p.id: p.title
        for p in db.scalars(
            select(KBItem).where(KBItem.id.in_({x.product_kb_id for x in leads if x.product_kb_id}))
        )
    }
    enrolled = dict(
        db.execute(
            select(Enrollment.product_lead_id, Enrollment.status)
            .where(Enrollment.product_lead_id.in_([x.id for x in leads]))
            .order_by(Enrollment.created_at)
        ).all()
    )
    out = []
    for lead in leads:
        account = accounts.get(lead.account_id)
        contact = contacts.get(lead.contact_id) if lead.contact_id else None
        out.append(
            {
                "id": lead.id,
                "product_kb_id": lead.product_kb_id,
                "product_title": products.get(lead.product_kb_id) if lead.product_kb_id else None,
                "account_id": lead.account_id,
                "account_name": account.name if account else "",
                "website": account.website if account else None,
                "contact_id": lead.contact_id,
                "contact_name": contact.name if contact else None,
                "contact_email": contact.email if contact else None,
                "fit_score": lead.fit_score,
                "status": lead.status,
                "source": lead.source,
                "notes": lead.notes,
                "enrichment": lead.enrichment,
                "enriched_at": lead.enriched_at,
                "demo_status": lead.demo_status,
                "demo_history": lead.demo_history or [],
                "enrollment_status": enrolled.get(lead.id),
                "created_at": lead.created_at,
            }
        )
    return out
