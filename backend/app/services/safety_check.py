"""Pilot data-safety check (ENG-08).

Run it on the production server, with the production .env, before real data goes in and again
before the pilot report:

    docker compose exec api python -m app.services.safety_check --out /data/safety.md

It reads configuration and data and writes nothing to the database. It reports, as a Markdown
table that can be saved in docs/pilot/:

- configuration that must be right in production (secret key, secure cookies, no default
  passwords, no outreach sending, webhook secret);
- accounts and users (roles, default passwords still in use, many admins);
- confidential records: how many, and whether any AI result was ever stored for one;
- the Redactor on a sample with every kind of personal value;
- the route check: every endpoint refuses a caller who is not logged in.

The full role-by-role route test is `pytest tests/test_route_security.py`; this script runs its
unauthenticated half against the live configuration.
"""

import argparse
import os
import stat
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.redactor import Redactor
from app.core import route_audit
from app.core.config import KNOWN_DEFAULT_PASSWORDS, Settings, get_settings
from app.core.security import verify_password
from app.models.accounts import Account, Opportunity
from app.models.core import AIResult, User
from app.models.kb import KBItem
from app.models.mail import Mailbox

Status = Literal["pass", "warn", "fail"]
DEFAULT_DB_PASSWORDS = {"novu", "postgres", "password", "changeme"}
# Passwords that appear in this repository, in the spellings people type (the list in config is
# lower case, but a stored hash is case sensitive).
DEFAULT_PASSWORD_CANDIDATES = sorted(
    {*KNOWN_DEFAULT_PASSWORDS, *(p.capitalize() for p in KNOWN_DEFAULT_PASSWORDS)}
    | {"Admin-Local-12345", "E2e-Password-12345", "Admin-Local-12345-own"}
)
SAMPLE = (
    "Mr Hamid Raza (hamid.raza@bank.example, 0300-1234567, CNIC 35202-1234567-1) approved "
    "PKR 12,500,000 for the AML project."
)
SAMPLE_SECRETS = (
    "Hamid Raza",
    "hamid.raza@bank.example",
    "0300-1234567",
    "35202-1234567-1",
    "12,500,000",
)


@dataclass
class Check:
    area: str
    name: str
    status: Status
    detail: str


def _c(area: str, name: str, ok: bool, detail: str, *, level: Status = "fail") -> Check:
    return Check(area, name, "pass" if ok else level, detail)


def config_checks(s: Settings) -> list[Check]:
    out = [
        _c("Config", "APP_ENV is production", s.is_production, f"APP_ENV={s.app_env}"),
        _c("Config", "Cookies are secure (HTTPS only)", s.cookie_secure, f"{s.cookie_secure}"),
        _c(
            "Config",
            "APP_SECRET_KEY is set and strong",
            len(s.app_secret_key) >= 32 and not s.app_secret_key.startswith("change-me"),
            f"{len(s.app_secret_key)} characters",
        ),
        _c(
            "Config",
            "Outreach sending is off for the pilot",
            not s.outreach_sending_enabled,
            f"OUTREACH_SENDING_ENABLED={s.outreach_sending_enabled}",
        ),
        _c(
            "Config",
            "Website inquiry webhook has a secret",
            bool(s.inquiry_webhook_secret),
            "set" if s.inquiry_webhook_secret else "unset: the webhook is off",
            level="warn",
        ),
        _c(
            "Config",
            "WhatsApp (paid) channel is off",
            not s.whatsapp_enabled,
            f"WHATSAPP_ENABLED={s.whatsapp_enabled}",
        ),
        _c(
            "Config",
            "AI keys are present (not shown)",
            bool(s.gemini_api_key),
            f"Gemini {'set' if s.gemini_api_key else 'missing'}, "
            f"Groq {'set' if s.groq_api_key else 'missing: no fallback'}",
            level="warn",
        ),
    ]
    db_password = s.database_url.split("@", 1)[0].rsplit(":", 1)[-1]
    out.append(
        _c(
            "Config",
            "Database password is not a default",
            db_password.lower() not in DEFAULT_DB_PASSWORDS and len(db_password) >= 12,
            "checked, not shown",
        )
    )
    return out


def file_checks(s: Settings) -> list[Check]:
    out = []
    root = Path(s.file_storage_dir)
    if root.exists() and os.name == "posix":
        mode = stat.S_IMODE(root.stat().st_mode)
        out.append(
            _c(
                "Files",
                "File storage is not readable by other users",
                not mode & stat.S_IROTH,
                f"{root} mode {mode:o}",
                level="warn",
            )
        )
    return out


def user_checks(db: Session) -> list[Check]:
    users = list(db.scalars(select(User).where(User.is_active.is_(True))))
    weak = [
        u.email
        for u in users
        if any(verify_password(u.password_hash, p) for p in DEFAULT_PASSWORD_CANDIDATES)
    ]
    admins = [u for u in users if "admin" in (u.roles or [])]
    no_role = [u.email for u in users if not u.roles]
    pending = [u.email for u in users if u.must_change_password]
    return [
        _c(
            "Users",
            "No active user has a default password",
            not weak,
            "none" if not weak else f"change now: {', '.join(weak)}",
        ),
        _c(
            "Users",
            "One to three Admins",
            1 <= len(admins) <= 3,
            f"{len(admins)} admin(s)",
            level="warn",
        ),
        _c(
            "Users",
            "Every active user has a role",
            not no_role,
            "yes" if not no_role else f"no role: {', '.join(no_role)}",
            level="warn",
        ),
        Check(
            "Users",
            "Users who have not yet replaced their first password",
            "pass" if not pending else "warn",
            f"{len(pending)}" + (f": {', '.join(pending)}" if pending else ""),
        ),
        _c(
            "Users",
            "Active users have a 2-step login (Admins)",
            all(u.totp_enabled for u in admins),
            f"{sum(1 for u in admins if u.totp_enabled)} of {len(admins)} Admins",
            level="warn",
        ),
    ]


def data_checks(db: Session) -> list[Check]:
    accounts = int(
        db.scalar(select(func.count(Account.id)).where(Account.confidential.is_(True))) or 0
    )
    opps = int(
        db.scalar(select(func.count(Opportunity.id)).where(Opportunity.confidential.is_(True))) or 0
    )
    account_ids = select(Account.id).where(Account.confidential.is_(True))
    sent = int(
        db.scalar(
            select(func.count(AIResult.id)).where(
                AIResult.entity_type == "account",
                AIResult.entity_id.in_(account_ids),
                AIResult.status == "ok",
            )
        )
        or 0
    )
    nda_items = int(db.scalar(select(func.count(KBItem.id)).where(KBItem.is_nda.is_(True))) or 0)
    boxes = list(db.scalars(select(Mailbox).where(Mailbox.is_active.is_(True))))
    return [
        Check(
            "Confidential",
            "Confidential accounts and opportunities",
            "pass" if accounts + opps else "warn",
            f"{accounts} account(s), {opps} opportunity(ies) flagged. Zero is suspicious for "
            "banks: confirm sensitive clients are flagged.",
        ),
        _c(
            "Confidential",
            "No AI answer was stored for a confidential account",
            sent == 0,
            f"{sent} found",
        ),
        Check(
            "Confidential",
            "Knowledge base items marked NDA (never used in client-facing drafts)",
            "pass",
            f"{nda_items} item(s)",
        ),
        _c(
            "Mail",
            "Every active mailbox has its password in the server environment",
            all(os.environ.get(b.secret_ref) for b in boxes),
            f"{len(boxes)} mailbox(es)",
            level="warn",
        ),
    ]


def redactor_check() -> Check:
    red = Redactor(known_names=["Hamid Raza"])
    cleaned = red.redact(SAMPLE)
    leaked = [v for v in SAMPLE_SECRETS if v.lower() in cleaned.lower()]
    restored = red.restore(cleaned) == SAMPLE
    return _c(
        "Redactor",
        "Names, e-mails, phones, CNIC and amounts are hidden before an AI call",
        not leaked and restored,
        "sample clean and restored" if not leaked and restored else f"leaked: {leaked}",
    )


def route_check() -> Check:
    from fastapi.testclient import TestClient

    from app.main import app

    routes = route_audit.list_routes(app)
    doors = route_audit.open_doors(TestClient(app), routes)
    return _c(
        "Routes",
        f"All {len(routes)} endpoints refuse a caller who is not logged in",
        not doors,
        "yes" if not doors else "; ".join(doors[:10]),
    )


def run_checks(db: Session, settings: Settings | None = None) -> list[Check]:
    s = settings or get_settings()
    return [
        *config_checks(s),
        *file_checks(s),
        *user_checks(db),
        *data_checks(db),
        redactor_check(),
        route_check(),
    ]


ICON = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}


def render(checks: list[Check], *, environment: str, when: datetime | None = None) -> str:
    when = when or datetime.now(UTC)
    fails = [c for c in checks if c.status == "fail"]
    warns = [c for c in checks if c.status == "warn"]
    verdict = "NOT READY: fix every FAIL" if fails else "Ready (review the WARN lines)"
    lines = [
        "# Pilot data-safety report",
        "",
        f"- Run: {when:%Y-%m-%d %H:%M} UTC, APP_ENV={environment}",
        f"- Result: **{verdict}**. {len(checks)} checks: "
        f"{len(checks) - len(fails) - len(warns)} pass, {len(warns)} warn, {len(fails)} fail.",
        "",
        "| Area | Check | Result | Detail |",
        "| --- | --- | --- | --- |",
    ]
    for c in checks:
        detail = c.detail.replace("|", "/").replace("\n", " ")
        lines.append(f"| {c.area} | {c.name} | {ICON[c.status]} | {detail} |")
    lines += [
        "",
        "Not covered here: the role-by-role route test (`pytest tests/test_route_security.py`) "
        "and the confidential-record AI tests (`pytest tests/test_confidential_ai.py`), which "
        "run in CI against mocked providers.",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    from app.core.db import get_sessionmaker

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", help="also write the report to this file")
    args = parser.parse_args(argv)
    with get_sessionmaker()() as db:
        checks = run_checks(db)
    report = render(checks, environment=get_settings().app_env)
    print(report)
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
    return 1 if any(c.status == "fail" for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
