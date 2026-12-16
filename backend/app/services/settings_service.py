"""Runtime settings stored in the `settings` table (CORE-03).

Secrets are never stored here: they come from environment variables only. Keys or nested
fields that look like secrets are rejected on write.
"""

import copy
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.core import Setting

# Free-tier limits are only starting values: the Admin must check Google AI Studio and the Groq
# console at deployment time and update these settings (BRD Section 7). The limiter enforces
# 80% of these numbers.
DEFAULTS: dict[str, Any] = {
    "company_profile": {
        "name": "NovuLabs",
        "website": "https://www.novulabs.net",
        "address": "I-10/3, Islamabad, Pakistan",
        "timezone": "Asia/Karachi",
        "currencies": ["PKR", "USD"],
    },
    # Architect Assist (AA-03, AA-04, AA-06, AA-08). Templates: an uploaded DOCX replaces the
    # built-in one (Admin -> Architect Assist). Weekend days: 0 = Monday ... 6 = Sunday.
    "architect_assist": {
        "sla_business_days": 5,
        "sla_alert_days": [3, 4],
        "weekend_days": [5, 6],
        "nda_template_file_id": None,
        "proposal_template_file_id": None,
        "nda_signatory": "[TO CONFIRM] Name, Title",
        "nda_term_years": 2,
        "proposal_currency": "PKR",
        "proposal_validity_days": 30,
        # Inquiries from these domains are people, not companies: no account is named after them.
        "personal_email_domains": [
            "gmail.com",
            "yahoo.com",
            "hotmail.com",
            "outlook.com",
            "live.com",
            "icloud.com",
            "proton.me",
            "protonmail.com",
        ],
    },
    # Product Lane outreach (PL-04, PL-06). Sending window in company time (PKT); working days
    # 0 = Monday ... 6 = Sunday; public holidays (Architect Assist holidays) are skipped too.
    # Each mailbox has its own daily_limit (default 40). Gaps between two sends from one
    # mailbox: min_gap_minutes plus a random 0..max_jitter_minutes.
    "outreach": {
        "window_start": "10:00",
        "window_end": "17:00",
        "working_days": [0, 1, 2, 3, 4],
        "skip_holidays": True,
        "min_gap_minutes": 4,
        "max_jitter_minutes": 6,
        "step_jitter_hours": 3,
        "max_per_run": 50,
        "default_daily_limit": 40,
        "personalize_with_ai": True,
        "footer": "You received this because your organisation may benefit from {product}. "
        "{company}, {address}.",
    },
    "thresholds": {
        "tender_alert_score": 70,
        "tender_digest_score": 40,
        "regulatory_task_score": 60,
        "signal_alert_score": 70,
        "kb_doc_expiry_alert_days": 30,
    },
    "schedules": {
        "kb_doc_expiry_check": "0 8 * * *",
        "kb_reembed_pending": "30 * * * *",
        # Default for new tender sources; each source keeps its own schedule_cron (TR-02).
        # Hourly Mon-Sat 09:00-18:00 PKT, twice on Sunday (D-78); `;` separates crons.
        "tender_crawl": "0 9-18 * * 1-6; 0 6,14 * * 0",
        "regulatory_crawl": "0 7 * * *",
        "account_list_import": "0 5 * * 1",
        "signal_crawl": "0 8,16 * * *",
        "signal_ai_pending": "55 * * * *",
        "website_check": "0 3 1 * *",
        "proposal_sla_check": "15 * * * *",
        "inquiry_brief_pending": "40 * * * *",
        "outreach_send": "*/5 * * * *",
        "outreach_ai_pending": "20 * * * *",
        "regulatory_ai_pending": "50 * * * *",
        "warmth_recalc": "30 1 * * *",
        "task_overdue": "0 9 * * *",
        "mailbox_poll": "*/5 * * * *",
        "tender_digest": "0 9 * * *",
        "tender_deadline_reminders": "0 */2 * * *",
        "tender_ai_pending": "45 * * * *",
        "weekly_digest": "0 9 * * 1",
    },
    "tender_radar": {
        # Free pre-filter (Section 7, rule 5): only tenders mentioning one of these words go
        # to the AI. Whole words or phrases; a keyword with a capital letter (IT, AI, ERP)
        # must match exactly, others ignore case.
        "it_keywords": [
            "software",
            "application",
            "app",
            "apps",
            "mobile app",
            "website",
            "web portal",
            "portal",
            "information technology",
            "IT",
            "ICT",
            "ERP",
            "CRM",
            "HRMIS",
            "MIS",
            # Spelled-out forms: the pre-filter only removes obvious non-IT, the AI decides.
            "information system",
            "information systems",
            "management information system",
            "computerization",
            "computerisation",
            "e-governance",
            "online system",
            "LMS",
            "database",
            "digital",
            "digitization",
            "digitalization",
            "automation",
            "system development",
            "system integration",
            "API",
            "cloud",
            "hosting",
            "data center",
            "cyber",
            "AML",
            "CFT",
            "goAML",
            "core banking",
            "fintech",
            "e-commerce",
            "android",
            "iOS",
            "dashboard",
            "analytics",
            "artificial intelligence",
            "AI",
            "machine learning",
            "chatbot",
            "computerization",
            "computer",
            "networking",
            "e-procurement",
            "e-office",
            "SaaS",
        ],
        # Sector owners moved to Admin -> Sectors (SEC-02, D-77).
        "reminder_days": [7, 3, 1, 0],
        # Pages of each tender document read for AI extraction (Section 7, rule 5).
        "max_document_pages": 20,
        "max_attachments": 3,
    },
    # Alert e-mail over SMTP (ENG-02). Keep alerts_per_hour below the mail host's hourly
    # sending limit (Hostidium: ask support; cPanel shared plans are often 100-500 per hour).
    # Alerts over the limit wait and go out in the next hour; none are dropped.
    "mail": {"alerts_per_hour": 50},
    "notification_channels": {
        "email": True,
        "telegram": True,
        "slack": True,
        "whatsapp": False,
    },
    "ai": {
        "provider_order": ["gemini", "groq"],
        "limit_fraction": 0.8,
        "models": {
            # Groq retired llama-3.3-70b-versatile for free keys on 2026-08-16 (D-182).
            "fast": {"gemini": "gemini-3.5-flash-lite", "groq": "openai/gpt-oss-120b"},
            "long": {"gemini": "gemini-3.8-flash", "groq": "openai/gpt-oss-120b"},
            "embedding": {"gemini": "gemini-embedding-001"},
            # Speech to text (AA-05): Whisper on Groq only.
            "speech": {"groq": "whisper-large-v3-turbo"},
        },
        # Per provider/model: requests per minute, tokens per minute, requests per day.
        # Sources and dates in D-182. Google shows free-tier numbers only inside AI Studio, so
        # the Gemini values are conservative placeholders: the Admin copies the real ones from
        # AI Studio. Groq values are from console.groq.com/docs/rate-limits (2026-12-14).
        "limits": {
            "gemini:gemini-3.5-flash-lite": {"rpm": 10, "tpm": 250000, "rpd": 250},
            "gemini:gemini-3.8-flash": {"rpm": 5, "tpm": 250000, "rpd": 100},
            "gemini:gemini-embedding-001": {"rpm": 100, "tpm": 30000, "rpd": 1000},
            "groq:openai/gpt-oss-120b": {"rpm": 10, "tpm": 8000, "rpd": 100},
            # Whisper is limited by requests and audio seconds (7,200 per day published);
            # tpm is not used for audio.
            "groq:whisper-large-v3-turbo": {"rpm": 10, "tpm": 10000000, "rpd": 100},
        },
        # Providers that contractually do not train on prompts (paid tiers). Confidential
        # records may use AI only through these. Empty by default (C1, Section 7).
        "no_training_providers": [],
    },
}

_SECRET_KEY_RE = re.compile(r"(api[_-]?key|password|secret|token|webhook)", re.IGNORECASE)
_ALLOWED_SECRET_LIKE_KEYS = {"no_training_providers"}


def _check_no_secrets(value: Any, path: str) -> None:
    if isinstance(value, dict):
        for k, v in value.items():
            if _SECRET_KEY_RE.search(str(k)) and k not in _ALLOWED_SECRET_LIKE_KEYS:
                raise AppError(
                    f"'{path}.{k}' looks like a secret. Secrets must be set as environment "
                    "variables, never stored in the database.",
                    code="secret_in_settings",
                )
            _check_no_secrets(v, f"{path}.{k}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            _check_no_secrets(v, f"{path}[{i}]")


def _merge(base: Any, override: Any) -> Any:
    if isinstance(base, dict) and isinstance(override, dict):
        merged = copy.deepcopy(base)
        for k, v in override.items():
            merged[k] = _merge(base.get(k), v) if k in base else copy.deepcopy(v)
        return merged
    return copy.deepcopy(override)


def get_all(db: Session) -> dict[str, Any]:
    stored = {s.key: s.value for s in db.scalars(select(Setting))}
    result = {
        k: _merge(v, stored[k]) if k in stored else copy.deepcopy(v) for k, v in DEFAULTS.items()
    }
    for k, v in stored.items():
        result.setdefault(k, v)
    return result


def get(db: Session, key: str) -> Any:
    return get_all(db).get(key)


def update(db: Session, changes: dict[str, Any]) -> dict[str, Any]:
    for key, value in changes.items():
        if key not in DEFAULTS:
            raise AppError(f"Unknown setting '{key}'", code="unknown_setting")
        _check_no_secrets(value, key)
        row = db.scalar(select(Setting).where(Setting.key == key))
        current = row.value if row else {}
        new_value = _merge(current, value)
        if row is None:
            db.add(Setting(key=key, value=new_value))
        else:
            row.value = new_value
    db.commit()
    return get_all(db)
