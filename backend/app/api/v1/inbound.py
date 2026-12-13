"""Inbound endpoints without a login: the novulabs.net Quick Inquiry webhook (AA-01) and the
outreach unsubscribe link (PL-04).

Quick Inquiry webhook:

Not a browser endpoint: the website's server (or its form plugin) posts here with a shared
secret in the `X-Webhook-Secret` header. CSRF does not apply (no cookies); instead:
- the webhook is off (503) until INQUIRY_WEBHOOK_SECRET is set in .env;
- the secret is compared in constant time;
- each client IP may post at most WEBHOOK_PER_HOUR times an hour;
- the body is limited to 64 KB, JSON or form-encoded;
- a filled honeypot field (`_gotcha`) is accepted and dropped (spam bots).
"""

import hmac
import html
import json
from typing import Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from app.api.deps import DB
from app.core.config import get_settings
from app.core.errors import AppError, NotFound, TooManyRequests, Unauthorized
from app.core.logging import client_ip_var
from app.core.redis import get_redis
from app.models.accounts import Contact
from app.models.outreach import Enrollment
from app.schemas.assist import WebhookAck, WebInquiry
from app.services import inquiry_service, outreach_service, settings_service

router = APIRouter(prefix="/inbound", tags=["inbound"])

MAX_BODY = 64 * 1024
WEBHOOK_PER_HOUR = 30
# Field names used by common WordPress form plugins, mapped to ours.
ALIASES = {
    "name": ("name", "full_name", "fullname", "your-name", "your_name"),
    "email": ("email", "your-email", "your_email", "email_address"),
    "phone": ("phone", "mobile", "your-phone", "phone_number", "contact_number"),
    "company": ("company", "organization", "organisation", "company_name", "your-company"),
    "website": ("website", "company_website", "url"),
    "message": ("message", "your-message", "details", "requirements", "comments"),
}


def _check_secret(request: Request) -> None:
    secret = get_settings().inquiry_webhook_secret
    if not secret:
        raise AppError(
            "The inquiry webhook is not configured", code="webhook_disabled", status_code=503
        )
    given = request.headers.get("x-webhook-secret") or ""
    if not hmac.compare_digest(given.encode(), secret.encode()):
        raise Unauthorized("Invalid webhook secret")


def _rate_limit() -> None:
    r = get_redis()
    key = f"inbound:inquiry:{client_ip_var.get() or 'unknown'}"
    count = r.incr(key)
    if count == 1:
        r.expire(key, 3600)
    if count > WEBHOOK_PER_HOUR:
        raise TooManyRequests("Too many inquiries from this address. Try again later.")


async def _payload(request: Request) -> dict[str, Any]:
    body = await request.body()
    if len(body) > MAX_BODY:
        raise AppError("Payload too large", code="payload_too_large", status_code=413)
    ctype = request.headers.get("content-type", "")
    try:
        if "json" in ctype:
            data = json.loads(body or b"{}")
            if not isinstance(data, dict):
                raise ValueError("not an object")
        else:
            data = {k: v[0] for k, v in parse_qs(body.decode("utf-8")).items()}
    except (ValueError, UnicodeDecodeError) as exc:
        raise AppError("Send JSON or a form-encoded body", code="validation_error") from exc
    return data


def _normalise(data: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    lowered = {str(k).lower(): v for k, v in data.items()}
    for field, names in ALIASES.items():
        for name in names:
            value = lowered.get(name)
            if value not in (None, ""):
                out[field] = str(value)
                break
    return out


@router.post("/inquiry", response_model=WebhookAck, status_code=202)
async def website_inquiry(request: Request, db: DB) -> WebhookAck:
    """AA-01: a Quick Inquiry form submission becomes an inquiry, an account, a contact and a
    Lead opportunity; the research brief is queued."""
    _check_secret(request)
    _rate_limit()
    raw = await _payload(request)
    form = WebInquiry.model_validate(_normalise(raw))
    if str(raw.get("_gotcha") or "").strip():
        raise AppError("Rejected", code="spam", status_code=422)
    safe_raw = {str(k)[:60]: str(v)[:2000] for k, v in list(raw.items())[:40]}
    # Database work is synchronous: keep it off the event loop.
    inquiry, created = await run_in_threadpool(
        inquiry_service.create_inquiry,
        db,
        form.model_dump(include=set(ALIASES)),
        channel="web_form",
        raw=safe_raw,
    )
    return WebhookAck(id=inquiry.id, created=created)


# ------------------------------------------------------------------ unsubscribe (PL-04)
# Every outreach e-mail links here. GET shows a confirmation page (link scanners open links
# without a person, so GET changes nothing); POST unsubscribes. Mail clients that support
# RFC 8058 POST here directly from the List-Unsubscribe-Post header ("one click").
UNSUBSCRIBE_PER_HOUR = 120
_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><title>{title}</title>
<style>body{{font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;
color:#111}}button{{font-size:1rem;padding:.6rem 1.2rem;border-radius:.4rem;border:1px solid #111;
background:#111;color:#fff;cursor:pointer}}</style></head><body><h1>{title}</h1>{body}</body></html>"""


def _unsubscribe_limit() -> None:
    r = get_redis()
    key = f"inbound:unsubscribe:{client_ip_var.get() or 'unknown'}"
    count = r.incr(key)
    if count == 1:
        r.expire(key, 3600)
    if count > UNSUBSCRIBE_PER_HOUR:
        raise TooManyRequests("Too many requests. Try again later.")


def _valid_token(token: str) -> bool:
    return 20 <= len(token) <= 64 and all(c.isalnum() or c in "-_" for c in token)


@router.get("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe_page(token: str, db: DB) -> HTMLResponse:
    _unsubscribe_limit()
    enr = (
        db.scalar(select(Enrollment).where(Enrollment.unsubscribe_token == token))
        if _valid_token(token)
        else None
    )
    if enr is None:
        body = "<p>This unsubscribe link is not valid.</p>"
        return HTMLResponse(_PAGE.format(title="Link not valid", body=body), status_code=404)
    company = html.escape(settings_service.get(db, "company_profile").get("name", ""))
    contact = db.get(Contact, enr.contact_id)
    already = contact is not None and (
        outreach_service.suppression_reason(db, contact.email) == "unsubscribe"
    )
    if enr.status == "unsubscribed" or already:
        body = f"<p>You are unsubscribed. {company} will not e-mail you again.</p>"
        return HTMLResponse(_PAGE.format(title="Unsubscribed", body=body))
    body = (
        f"<p>Stop all e-mails from {company} to this address?</p>"
        f'<form method="post" action="{html.escape(token)}">'
        '<button type="submit">Unsubscribe</button></form>'
    )
    return HTMLResponse(_PAGE.format(title="Unsubscribe", body=body))


@router.post("/unsubscribe/{token}", response_class=HTMLResponse, include_in_schema=False)
def unsubscribe(token: str, db: DB) -> HTMLResponse:
    _unsubscribe_limit()
    if not _valid_token(token):
        raise NotFound("This unsubscribe link is not valid")
    outreach_service.unsubscribe(db, token)
    company = html.escape(settings_service.get(db, "company_profile").get("name", ""))
    body = f"<p>You are unsubscribed. {company} will not e-mail you again.</p>"
    return HTMLResponse(_PAGE.format(title="Unsubscribed", body=body))
