"""Website checks for accounts (SG-03): one polite request to each account's public home page.

Looks for no HTTPS, a slow page, no mobile viewport, an old copyright year and outdated
technology. Accounts with problems get a `website` signal (once per account per month), which
is scored like any other signal. Certificate errors are recorded, never bypassed, and pages
that robots.txt closes to crawlers are not fetched.
"""

import asyncio
import logging
import re
import uuid
from datetime import date, timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.adapters.http import Fetcher, FetchError, FetchResult, RobotsDisallowed
from app.core.db import utcnow
from app.core.errors import AppError
from app.models.accounts import Account, Signal
from app.models.core import JobRun
from app.services import sector_service, signal_service

log = logging.getLogger(__name__)

SLOW_MS = 3000
STALE_YEARS = 2
RECHECK_AFTER = timedelta(days=28)
MAX_PER_RUN = 500

ISSUE_LABELS = {
    "no_https": "no HTTPS",
    "tls_error": "certificate error",
    "slow": "slow to load",
    "not_mobile": "not mobile friendly",
    "stale": "not updated recently",
    "outdated_tech": "outdated technology",
}

_VIEWPORT = re.compile(r"<meta[^>]+name=[\"']viewport[\"']", re.I)
_GENERATOR = re.compile(
    r"<meta[^>]+name=[\"']generator[\"'][^>]+content=[\"']([^\"']{1,80})[\"']", re.I
)
_COPYRIGHT = re.compile(
    r"(?:©|&copy;|&#169;|copyright)[^<]{0,40}?((?:19|20)\d{2})(?:\s*(?:-|–|&ndash;)\s*((?:19|20)\d{2}))?",
    re.I,
)
_OLD_JQUERY = re.compile(r"jquery[-./@ ]v?1\.\d+(?:\.\d+)?(?:\.min)?\.js|jquery/1\.\d+", re.I)


def home_url(website: str) -> str:
    value = website.strip()
    if "://" not in value:
        value = f"https://{value}"
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.netloc or "." not in parts.netloc:
        raise ValueError(f"Not a website address: {website}")
    return f"{parts.netloc}{parts.path or '/'}"


def technologies(html: str, headers: dict[str, str]) -> tuple[list[str], list[str]]:
    """(detected technologies, the outdated ones among them)."""
    found: list[str] = []
    old: list[str] = []
    lowered = html.lower()
    if m := _GENERATOR.search(html):
        generator = m.group(1).strip()
        found.append(generator)
        if re.match(r"(?i)(joomla!? 1\.|wordpress [1-4]\.|drupal [67]\b)", generator):
            old.append(generator)
    for marker, name in (
        ("wp-content/", "WordPress"),
        ("cdn.shopify.com", "Shopify"),
        ("static.wixstatic.com", "Wix"),
    ):
        if marker in lowered and not any(name.lower() in f.lower() for f in found):
            found.append(name)
    if _OLD_JQUERY.search(html):
        found.append("jQuery 1.x")
        old.append("jQuery 1.x")
    powered = headers.get("x-powered-by")
    if powered:
        found.append(powered[:80])
        if re.match(r"(?i)php/[45]\.", powered):
            old.append(powered[:80])
    return found, old


def latest_year(html: str, headers: dict[str, str], today: date) -> int | None:
    years = [int(y) for m in _COPYRIGHT.finditer(html) for y in m.groups() if y]
    years = [y for y in years if y <= today.year]
    if years:
        return max(years)
    m = re.search(r"\b((?:19|20)\d{2})\b", headers.get("last-modified", ""))
    return int(m.group(1)) if m else None


def analyse(res: FetchResult, today: date) -> dict[str, Any]:
    html = res.content.decode("utf-8", errors="replace")
    found, old = technologies(html, res.headers)
    year = latest_year(html, res.headers, today)
    viewport = bool(_VIEWPORT.search(html))
    issues = []
    if res.url.startswith("http://"):
        issues.append("no_https")
    if res.elapsed_ms is not None and res.elapsed_ms > SLOW_MS:
        issues.append("slow")
    if not viewport:
        issues.append("not_mobile")
    if year is not None and year <= today.year - STALE_YEARS:
        issues.append("stale")
    if old:
        issues.append("outdated_tech")
    return {
        "url": res.url,
        "reachable": True,
        "https": res.url.startswith("https://"),
        "load_ms": res.elapsed_ms,
        "viewport": viewport,
        "last_updated_year": year,
        "technologies": found,
        "outdated": old,
        "issues": issues,
    }


def _is_tls_error(exc: FetchError) -> bool:
    return "CERTIFICATE" in str(exc).upper() or "SSL" in str(exc).upper()


async def check(fetcher: Fetcher, website: str, today: date) -> dict[str, Any]:
    """HTTPS first; if that fails, plain HTTP, to tell "no HTTPS" from "site down"."""
    target = home_url(website)
    try:
        return analyse(await fetcher.get(f"https://{target}", cache=False), today)
    except RobotsDisallowed:
        return {"url": f"https://{target}", "reachable": None, "skipped": "robots", "issues": []}
    except FetchError as https_error:
        problem = "tls_error" if _is_tls_error(https_error) else "no_https"
        try:
            result = analyse(await fetcher.get(f"http://{target}", cache=False), today)
        except FetchError as exc:
            return {
                "url": f"https://{target}",
                "reachable": False,
                "error": str(exc)[:300],
                "issues": ["tls_error"] if problem == "tls_error" else [],
            }
        if not result["https"] and problem not in result["issues"]:
            result["issues"].insert(0, problem)
        return result


def _describe(account: Account, result: dict[str, Any]) -> str:
    lines = [f"Website check of {account.name}: {result.get('url')}"]
    lines += [f"Problem: {ISSUE_LABELS[i]}" for i in result["issues"]]
    if result.get("load_ms") is not None:
        lines.append(f"Load time: {result['load_ms'] / 1000:.1f} s")
    if result.get("last_updated_year"):
        lines.append(f"Latest year shown on the page: {result['last_updated_year']}")
    if result.get("technologies"):
        lines.append(f"Technology: {', '.join(result['technologies'])}")
    return "\n".join(lines)


def store(db: Session, account: Account, result: dict[str, Any]) -> Signal | None:
    """Save the result on the account; create this month's signal when there are problems."""
    now = utcnow()
    account.website_check = {**result, "checked_at": now.isoformat()}
    account.website_checked_at = now
    db.commit()
    if not result["issues"]:
        return None
    hash_value = signal_service.dedupe_hash(
        "website_check", f"{account.id}|{now:%Y-%m}", account.name
    )
    if signal_service.find_by_hash(db, hash_value) is not None:
        return None
    problems = ", ".join(ISSUE_LABELS[i] for i in result["issues"])
    signal = signal_service.create_signal(
        db,
        signal_type="website",
        title=f"Website problems at {account.name}: {problems}",
        text=_describe(account, result),
        url=result.get("url"),
        city=account.city,
        account=account,
        origin="website_check",
        sectors=sector_service.get_sectors(db, "account", account.id) or None,
        hash_value=hash_value,
    )
    signal_service.enqueue_ai(signal.id)
    return signal


def check_account(db: Session, account: Account, fetcher: Fetcher | None = None) -> dict[str, Any]:
    if not account.website:
        raise AppError("The account has no website", code="validation_error")
    try:
        result = asyncio.run(check(fetcher or Fetcher(), account.website, utcnow().date()))
    except ValueError as exc:
        raise AppError(str(exc), code="validation_error") from exc
    store(db, account, result)
    return account.website_check or result


def run_all(
    db: Session, run: JobRun | None = None, fetcher: Fetcher | None = None
) -> tuple[int, int]:
    """Monthly job: accounts with a website that were not checked in the last four weeks."""
    ids: list[uuid.UUID] = list(
        db.scalars(
            select(Account.id)
            .where(
                Account.deleted_at.is_(None),
                Account.website.is_not(None),
                Account.website != "",
                or_(
                    Account.website_checked_at.is_(None),
                    Account.website_checked_at < utcnow() - RECHECK_AFTER,
                ),
            )
            .order_by(Account.website_checked_at.asc().nulls_first())
            .limit(MAX_PER_RUN)
        )
    )
    fetcher = fetcher or Fetcher()
    signals = 0
    for account_id in ids:
        account = db.get(Account, account_id)
        if account is None or not account.website:
            continue
        try:
            result = asyncio.run(check(fetcher, account.website, utcnow().date()))
        except Exception as exc:  # one bad site must not stop the run
            log.warning("website_check_failed", extra={"account": str(account_id)}, exc_info=True)
            result = {"reachable": False, "error": str(exc)[:300], "issues": []}
        before = signals
        if store(db, account, result) is not None:
            signals = before + 1
    return len(ids), signals
