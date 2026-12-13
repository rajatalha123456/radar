"""Lead enrichment from the lead's own public website (PL-03, P2).

Reads the account's home page and at most one same-site Contact page through the polite
Fetcher (robots.txt, 3 s per host, honest User-Agent, TLS verified) with the SSRF guard used
for research briefs. It keeps only what the company itself publishes: a short description,
e-mail addresses and phone numbers shown on its pages, and a rule-based ICP fit score. No AI
is used and nothing is guessed (no e-mail pattern guessing). A person found this way becomes
a contact only when a user clicks "Add as contact"; the data source records the page.
"""

import asyncio
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

from sqlalchemy.orm import Session

from app.adapters.http import Fetcher, FetchError
from app.core.db import utcnow
from app.core.errors import AppError, Conflict
from app.models.accounts import Account, Contact, ProductLead
from app.models.core import User
from app.services import contact_service, product_service
from app.services.brief_service import page_text, public_url_error

_CONTACT = re.compile(r"(?i)\bcontact\b|get in touch|reach us")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,24}")
# Pakistani numbers as published: +92 / 0092 / 0 followed by 9-10 digits, spaces or dashes.
_PHONE = re.compile(r"(?:\+92|0092|\b0)[\s\-()]*\d{2,4}[\s\-()]*\d{3,4}[\s\-]*\d{3,4}\b")
# Placeholder and tracking addresses that appear in page code, not real mailboxes.
_NOT_PERSONAL = ("@example.com", "@domain.com", "@email.com", "yourdomain", "sentry", "wixpress")
_IMAGE_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
MAX_FOUND = 10


def find_emails(html: str, site_host: str) -> list[str]:
    found: list[str] = []
    for raw in _EMAIL.findall(html):
        email = raw.strip(".").lower()
        if email.endswith(_IMAGE_EXT) or any(x in email for x in _NOT_PERSONAL):
            continue
        if email not in found:
            found.append(email)
    # Addresses on the company's own domain first.
    base = site_host.removeprefix("www.")
    found.sort(key=lambda e: 0 if e.split("@")[1].endswith(base) else 1)
    return found[:MAX_FOUND]


def find_phones(text: str) -> list[str]:
    out: list[str] = []
    for raw in _PHONE.findall(text):
        digits = re.sub(r"\D", "", raw)
        if digits.startswith("0092"):
            digits = digits[2:]
        if digits.startswith("92"):
            digits = "0" + digits[2:]
        if 10 <= len(digits) <= 11 and digits not in out:
            out.append(digits)
    return out[:MAX_FOUND]


async def read_site(url: str, fetcher: Fetcher | None = None) -> dict[str, Any]:
    if blocked := public_url_error(url):
        raise AppError(blocked, code="blocked_url")
    fetcher = fetcher or Fetcher(url_guard=public_url_error)
    try:
        home = await fetcher.get(url)
    except FetchError as exc:
        raise AppError(f"Could not read {url}: {str(exc)[:200]}", code="fetch_failed") from exc
    if "html" not in home.content_type:
        raise AppError(f"Not an HTML page ({home.content_type})", code="fetch_failed")
    pages = [home.url]
    html = home.content.decode("utf-8", errors="replace")
    text, links = page_text(home.content)
    host = urlsplit(home.url).netloc
    contact_page = next(
        (
            urljoin(home.url, href)
            for href, label in links
            if _CONTACT.search(label or href)
            and urlsplit(urljoin(home.url, href)).netloc == host
            and not href.lower().startswith("mailto:")
        ),
        None,
    )
    same = contact_page is not None and contact_page.rstrip("/") == home.url.rstrip("/")
    if contact_page and not same and not public_url_error(contact_page):
        try:
            res = await fetcher.get(contact_page)
            if "html" in res.content_type:
                html += "\n" + res.content.decode("utf-8", errors="replace")
                pages.append(res.url)
        except FetchError:
            pass
    description = text[:600]
    plain = re.sub(r"<[^>]+>", " ", html)
    return {
        "description": description,
        "emails": find_emails(html, host),
        "phones": find_phones(plain),
        "pages": pages,
    }


def enrich(
    db: Session, lead: ProductLead, user: User, fetcher: Fetcher | None = None
) -> ProductLead:
    account = db.get(Account, lead.account_id)
    if account is None:
        raise AppError("Account not found", code="validation_error")
    if not account.website:
        raise AppError("Add the company's website to the account first", code="no_website")
    url = account.website if "//" in account.website else f"https://{account.website}"
    found = asyncio.run(read_site(url, fetcher))
    lead.enrichment = {**found, "by": user.name}
    lead.enriched_at = utcnow()
    if lead.product_kb_id:
        product = product_service.get_product(db, lead.product_kb_id)
        lead.fit_score = product_service.fit_score(db, product, account)
    db.commit()
    return lead


def add_contact_from_site(
    db: Session, lead: ProductLead, email: str, name: str | None, user: User
) -> Contact:
    """A published address becomes a contact on the lead's account (NFR-04 data source)."""
    email = (email or "").strip().lower()
    found = (lead.enrichment or {}).get("emails") or []
    if email not in found:
        raise AppError("Choose an address found on the website", code="validation_error")
    if contact_service.find_by_email(db, email):
        raise Conflict(f"A contact with e-mail {email} already exists")
    page = ((lead.enrichment or {}).get("pages") or ["the company website"])[-1]
    contact = contact_service.create_contact(
        db,
        {
            "account_id": lead.account_id,
            "name": (name or email.split("@")[0]).strip()[:200],
            "email": email,
            "data_source": f"Website {page}"[:200],
        },
        user,
    )
    if lead.contact_id is None:
        lead.contact_id = contact.id
        db.commit()
    return contact
