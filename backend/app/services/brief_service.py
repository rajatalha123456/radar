"""Research brief for a new inquiry (AA-02), through LLMService like every AI task.

The brief uses the company's public home page (and its "About" page if linked), fetched with
the polite fetcher (robots.txt, at least 3 s per host, no login), the inquiry, the account's
past interactions and the knowledge base. A confidential account or opportunity is not sent to
the AI.
"""

import asyncio
import ipaddress
import logging
import re
import socket
import uuid
from typing import Any
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser
from sqlalchemy.orm import Session

from app.adapters.http import Fetcher, FetchError
from app.ai.llm_service import AIUnavailable, LLMService, QuotaExhausted, QuotaWait
from app.core.db import utcnow
from app.models.accounts import Account, Opportunity
from app.models.assist import Inquiry
from app.models.core import User
from app.services import (
    account_ai,
    kb_service,
    notification_service,
    regulatory_ai,
    sector_service,
)

log = logging.getLogger(__name__)

PAGE_CHARS = 4000
_ABOUT = re.compile(r"(?i)\babout\b|who we are|company profile")


def page_text(content: bytes) -> tuple[str, list[tuple[str, str]]]:
    """(visible text, links) of an HTML page, without scripts, styles and navigation."""
    tree = LexborHTMLParser(content)
    links = [
        (a.attributes.get("href") or "", " ".join(a.text().split())) for a in tree.css("a[href]")
    ]
    for node in tree.css("script, style, noscript, svg, nav, header, footer, form"):
        node.decompose()
    title = tree.css_first("title")
    meta = tree.css_first("meta[name='description']")
    parts = [
        title.text().strip() if title else "",
        (meta.attributes.get("content") or "") if meta else "",
        tree.body.text(separator=" ") if tree.body else "",
    ]
    return " ".join(" ".join(parts).split())[:PAGE_CHARS], links


def public_url_error(url: str) -> str | None:
    """The website comes from a public form, so only public web addresses are fetched: no
    other schemes or ports, no loopback, private, link-local or reserved addresses (SSRF)."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return "Only http and https websites are read"
    if parts.port not in (None, 80, 443):
        return "Only websites on the standard ports are read"
    host = parts.hostname
    try:
        addresses = {ipaddress.ip_address(host)}
    except ValueError:
        if host.lower() == "localhost" or host.lower().endswith((".local", ".internal")):
            return "Not a public website"
        try:
            infos = socket.getaddrinfo(host, None)
        except (socket.gaierror, UnicodeError):
            return None  # the fetch fails on its own
        addresses = {ipaddress.ip_address(str(info[4][0]).split("%")[0]) for info in infos}
    if any(not a.is_global for a in addresses):
        return "Not a public website"
    return None


async def fetch_site(url: str, fetcher: Fetcher | None = None) -> tuple[str, str | None]:
    """(text, error). Home page plus one same-site "About" page."""
    if blocked := public_url_error(url):
        return "", blocked
    fetcher = fetcher or Fetcher(url_guard=public_url_error)
    try:
        home = await fetcher.get(url)
    except FetchError as exc:
        return "", str(exc)[:300]
    if "html" not in home.content_type:
        return "", f"Not an HTML page ({home.content_type})"
    text, links = page_text(home.content)
    host = urlsplit(home.url).netloc
    about = next(
        (
            urljoin(home.url, href)
            for href, label in links
            if _ABOUT.search(label or href) and urlsplit(urljoin(home.url, href)).netloc == host
        ),
        None,
    )
    if about and about.rstrip("/") != home.url.rstrip("/") and not public_url_error(about):
        try:
            res = await fetcher.get(about)
            if "html" in res.content_type:
                text += "\n\nAbout page: " + page_text(res.content)[0]
        except FetchError as exc:
            log.info("about_page_failed", extra={"url": about, "error": str(exc)[:200]})
    return text[: PAGE_CHARS * 2], None


def _inquiry_text(inquiry: Inquiry) -> str:
    return "\n".join(
        [
            f"Channel: {inquiry.channel}",
            f"From: {inquiry.name or '-'} <{inquiry.email or '-'}> {inquiry.phone or ''}".strip(),
            f"Company: {inquiry.company or '-'}",
            f"Website: {inquiry.website or '-'}",
            "",
            inquiry.message or "(no message)",
        ]
    )


def process_brief(
    db: Session,
    inquiry_id: uuid.UUID,
    llm: LLMService | None = None,
    fetcher: Fetcher | None = None,
) -> str:
    inquiry = db.get(Inquiry, inquiry_id)
    if inquiry is None:
        return "deleted"
    account = db.get(Account, inquiry.account_id) if inquiry.account_id else None
    opp = db.get(Opportunity, inquiry.opportunity_id) if inquiry.opportunity_id else None
    if (account is not None and account.confidential) or (opp is not None and opp.confidential):
        inquiry.brief_status = "needs_review"
        inquiry.brief_error = "Confidential account: the brief is not made by AI (Section 7)."
        db.commit()
        return inquiry.brief_status
    website = inquiry.website or (account.website if account else None)
    site_text, site_error = asyncio.run(fetch_site(website, fetcher)) if website else ("", None)
    try:
        out, allowed = _run(db, inquiry, account, site_text, llm or LLMService(db))
    except AIUnavailable as exc:
        inquiry.brief_status, inquiry.brief_error = "ai_unavailable", str(exc)
        db.commit()
        return inquiry.brief_status
    except (QuotaWait, QuotaExhausted) as exc:
        inquiry.brief_status, inquiry.brief_error = "waiting_quota", str(exc)
        db.commit()
        raise
    if out is None:
        db.commit()
        return inquiry.brief_status
    apply_output(db, inquiry, account, out, allowed, website, site_text, site_error)
    return inquiry.brief_status


def _run(
    db: Session,
    inquiry: Inquiry,
    account: Account | None,
    site_text: str,
    llm: LLMService,
) -> tuple[dict[str, Any] | None, set[str]]:
    sectors = sector_service.get_sectors(db, "account", account.id) if account else []
    primary = next((s for s in sectors if s != "other"), None)
    query = f"{inquiry.company or ''} {inquiry.message[:400]}"[:500]
    kb_text, allowed = regulatory_ai._kb_context(db, query, primary)
    history = account_ai._history_text(db, account) if account else ""
    run = llm.run(
        "account_brief",
        {
            "sectors": sector_service.prompt_sector_list(db),
            "account_types": sector_service.prompt_account_type_list(db),
            "inquiry": _inquiry_text(inquiry),
            "website": site_text or "(website not available)",
            "history": history or "(no past interactions)",
            "kb": kb_text,
        },
        data_level="internal",
        known_names=kb_service.known_names(db),
        entity_type="inquiry",
        entity_id=inquiry.id,
    )
    if run.status == "waiting_quota":
        assert run.retry_at is not None
        raise QuotaExhausted(run.retry_at)
    if run.status != "ok" or run.output is None:
        inquiry.brief_status = "needs_review"
        inquiry.brief_error = (
            "account_brief: AI output failed validation; " + "; ".join(run.errors[-3:])
        )[:2000]
        return None, allowed
    return run.output, allowed


def apply_output(
    db: Session,
    inquiry: Inquiry,
    account: Account | None,
    out: dict[str, Any],
    allowed: set[str],
    website: str | None,
    site_text: str,
    site_error: str | None,
) -> None:
    offers = out.get("matching_offers") or []
    sector = out.get("sector")
    valid_sector = sector if sector and sector_service.by_slug(db, [sector]) else None
    type_slug = out.get("account_type")
    valid_type = sector_service.account_type_by_slug(db, type_slug) if type_slug else None
    inquiry.brief = {
        **out,
        "sector": valid_sector,
        "account_type": valid_type.slug if valid_type else None,
        "matching_offers": [o for o in offers if o.get("kb_id") in allowed],
        "dropped_citations": [o.get("kb_id") for o in offers if o.get("kb_id") not in allowed],
        "website": website,
        "website_read": bool(site_text),
        "website_error": site_error,
    }
    inquiry.brief_status, inquiry.brief_error = "done", None
    inquiry.brief_at = utcnow()
    if account is not None:
        if valid_sector and not sector_service.has_user_tags(db, "account", account.id):
            sector_service.add_sectors(db, "account", account.id, [valid_sector], "ai")
        if valid_type and account.account_type_id is None:
            account.account_type_id = valid_type.id
    db.commit()
    architect = (
        db.get(User, inquiry.assigned_architect_id) if inquiry.assigned_architect_id else None
    )
    if architect is not None:
        notification_service.notify(
            db,
            architect,
            event_type="brief_ready",
            title=f"Research brief ready: {inquiry.company or inquiry.name or inquiry.email}"[:300],
            body=str(out.get("company_summary", ""))[:500],
            link=f"/pipeline/{inquiry.opportunity_id}",
            dedupe_key=f"brief_ready:{inquiry.id}",
        )
