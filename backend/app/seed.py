"""Seed data (Section 13, rule 8): admin user, sample knowledge base and rate card.

Run with `python -m app.seed`. Idempotent: existing rows (same email / title / role) are kept.

Facts about NovuLabs come only from BRD Section 2. Anything not in the BRD is marked
[TO CONFIRM] so nobody mistakes sample text for real company data (Section 7 guardrails).
Phase 1 adds the two verified tender sources and sample accounts and tenders. Every sample
tender title starts with [SAMPLE]. Phase 2 adds the sector and account-type lists, the SBP and
FMU regulatory sources (SECP and FATF disabled: they answer 403) and sample contacts, an
opportunity and a task.
"""

import secrets
import sys
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import admin_password_problem, get_settings
from app.core.db import get_sessionmaker
from app.core.security import hash_password
from app.models.accounts import Opportunity
from app.models.core import Source, User
from app.models.kb import KBItem, RateCard
from app.services import (
    account_service,
    contact_service,
    kb_service,
    pipeline_service,
    sector_service,
    tender_service,
)

FINANCE = ["banking-fintech", "insurance", "capital-markets"]

CAPABILITIES: list[dict[str, Any]] = [
    {
        "title": "AML/CFT compliance systems and goAML / FMU reporting",
        "body": (
            "NovuLabs' deepest expertise is AML/CFT compliance software for regulated financial "
            "institutions in Pakistan, including goAML report preparation and FMU Pakistan "
            "reporting. Typical scope: customer risk profiling, transaction monitoring "
            "scenarios, alert case management, suspicious and currency transaction reports "
            "(STR/CTR) in goAML XML. [TO CONFIRM: list of modules and client references]"
        ),
        "sectors": FINANCE,
        "technologies": ["goAML XML", "rules engine", "case management"],
        "keywords": [
            "AML",
            "CFT",
            "goAML",
            "FMU",
            "STR",
            "CTR",
            "transaction monitoring",
            "sanctions screening",
            "KYC",
            "risk profiling",
        ],
    },
    {
        "title": "Financial messaging integration: ISO 20022 and SWIFT XML",
        "body": (
            "Integration services for ISO 20022 and SWIFT XML messaging, connecting core "
            "banking and payment systems. [TO CONFIRM: message types delivered, e.g. pacs/camt]"
        ),
        "sectors": FINANCE,
        "technologies": ["ISO 20022", "SWIFT MX", "XML", "APIs"],
        "keywords": ["ISO 20022", "SWIFT", "payments", "integration", "RTGS", "core banking"],
    },
    {
        "title": "Healthcare integration with HL7 FHIR",
        "body": (
            "Healthcare software and HL7 FHIR integration for hospitals and health programmes: "
            "exchanging patient, encounter and lab data between systems. "
            "[TO CONFIRM: delivered projects]"
        ),
        "sectors": ["healthcare-pharma"],
        "technologies": ["HL7 FHIR", "APIs"],
        "keywords": ["HL7", "FHIR", "hospital information system", "EMR", "interoperability"],
    },
    {
        "title": "Enterprise software, websites and mobile apps",
        "body": (
            "Custom enterprise software, websites and mobile apps for government and public "
            "sector, e-commerce, manufacturing and logistics, and education."
        ),
        "sectors": [
            "government",
            "retail-ecommerce",
            "manufacturing",
            "logistics-transport",
            "education",
        ],
        "technologies": ["web", "mobile", "APIs"],
        "keywords": [
            "software development",
            "web portal",
            "mobile application",
            "ERP",
            "MIS",
            "e-governance",
            "automation",
        ],
    },
    {
        "title": "Cloud, APIs and AI automation",
        "body": "Cloud deployment, API development and AI automation for enterprise workflows.",
        "sectors": ["other"],
        "technologies": ["cloud", "APIs", "AI"],
        "keywords": ["cloud migration", "API", "AI", "automation", "chatbot", "OCR"],
    },
    {
        "title": "Custom SaaS and IT staff augmentation",
        "body": "Custom SaaS products built for clients, and staff augmentation with engineers.",
        "sectors": ["other"],
        "technologies": [],
        "keywords": ["SaaS", "staff augmentation", "outsourcing", "dedicated team"],
    },
]

PRODUCTS: list[dict[str, Any]] = [
    {
        "title": "EduCore",
        "sectors": ["education"],
        "attributes": {
            "icp": "Schools, colleges and universities [TO CONFIRM]",
            "pricing_notes": "[TO CONFIRM]",
            "demo_link": None,
        },
        "body": "Education management product. [TO CONFIRM: feature list]",
    },
    {
        "title": "Lexis",
        "sectors": ["legal-professional"],
        "attributes": {"icp": "Law firms", "pricing_notes": "[TO CONFIRM]", "demo_link": None},
        "body": "Law firm case management product. [TO CONFIRM: feature list]",
    },
    {
        "title": "Amanah Pool OS",
        "sectors": ["other"],
        "attributes": {"icp": "[TO CONFIRM]", "pricing_notes": "[TO CONFIRM]", "demo_link": None},
        "body": "[TO CONFIRM: product description]",
    },
    {
        "title": "Inventory Management",
        "sectors": ["manufacturing", "logistics-transport", "retail-ecommerce"],
        "attributes": {
            "icp": "SMEs holding stock [TO CONFIRM]",
            "pricing_notes": "[TO CONFIRM]",
            "demo_link": None,
        },
        "body": "Inventory management product. [TO CONFIRM: feature list]",
    },
    {
        "title": "Employee Management System",
        "sectors": ["other"],
        "attributes": {"icp": "[TO CONFIRM]", "pricing_notes": "[TO CONFIRM]", "demo_link": None},
        "body": "Employee management product (EMS). [TO CONFIRM: feature list]",
    },
    {
        "title": "NovuCommerce",
        "sectors": ["retail-ecommerce"],
        "attributes": {
            "icp": "Online retailers [TO CONFIRM]",
            "pricing_notes": "[TO CONFIRM]",
            "demo_link": None,
        },
        "body": "E-commerce product. [TO CONFIRM: feature list]",
    },
]

TEXT_BLOCKS: list[dict[str, Any]] = [
    {
        "title": "Company profile (short)",
        "body": (
            "NovuLabs is an enterprise software house headquartered in Islamabad (I-10/3), "
            "Pakistan. Its deepest expertise is AML/CFT compliance, including goAML and FMU "
            "Pakistan reporting, for regulated financial institutions. It also serves healthcare, "
            "government and public sector, e-commerce, manufacturing and logistics, and education "
            "with enterprise software, websites, mobile apps, ISO 20022 / SWIFT XML / HL7 FHIR "
            "integration, APIs, cloud, AI automation, custom SaaS and staff augmentation."
        ),
    },
    {
        "title": "Engagement model: talk to an architect",
        "body": (
            "Clients talk to an architect, not a sales rep: a free 45-minute discovery call with a "
            "senior architect, an NDA up front, and a written proposal within 5 business days."
        ),
    },
    {"title": "Delivery methodology", "body": "[TO CONFIRM: NovuLabs delivery methodology]"},
    {"title": "Support model", "body": "[TO CONFIRM: support tiers, hours and SLAs]"},
    {"title": "Security statement", "body": "[TO CONFIRM: security practices and certifications]"},
]

COMPANY_DOCS: list[dict[str, Any]] = [
    {
        "title": "SAMPLE - Tax registration certificate (replace with the real document)",
        "body": "[TO CONFIRM] Placeholder to demonstrate expiry alerts (KB-04).",
        "issue_date": date.today() - timedelta(days=340),
        "expiry_date": date.today() + timedelta(days=25),
    },
]

CASE_STUDIES: list[dict[str, Any]] = [
    {
        "title": "SAMPLE - AML transaction monitoring for a bank (client name hidden)",
        "is_nda": True,
        "sectors": ["banking-fintech"],
        "attributes": {
            "problem": "[TO CONFIRM]",
            "solution": "[TO CONFIRM]",
            "results": "[TO CONFIRM]",
        },
        "body": "Sample case-study record. Replace with a real, approved case study.",
        "technologies": ["goAML XML"],
        "keywords": ["AML", "goAML", "bank"],
    },
]

RATE_CARD = [
    ("Solution Architect", "0", "0"),
    ("Senior Software Engineer", "0", "0"),
    ("Software Engineer", "0", "0"),
    ("QA Engineer", "0", "0"),
    ("Project Manager", "0", "0"),
]


def seed_admin(db: Session) -> str | None:
    s = get_settings()
    email = s.admin_email.lower()
    if db.scalar(select(User).where(User.email == email)):
        return None
    if s.is_production and (problem := admin_password_problem(s.admin_password)):
        raise SystemExit(problem)
    password = s.admin_password or secrets.token_urlsafe(16)
    # Whoever set it up knows this password (it is in .env or was printed): the first login
    # must replace it, so no setup password stays in use.
    db.add(
        User(
            email=email,
            name=s.admin_name,
            password_hash=hash_password(password),
            roles=["admin"],
            must_change_password=True,
        )
    )
    db.commit()
    return None if s.admin_password else password


def seed_kb(db: Session, owner_id: Any) -> int:
    groups = [
        ("capability", CAPABILITIES),
        ("product", PRODUCTS),
        ("text_block", TEXT_BLOCKS),
        ("company_doc", COMPANY_DOCS),
        ("case_study", CASE_STUDIES),
    ]
    created = 0
    for kb_type, items in groups:
        for data in items:
            exists = db.scalar(
                select(KBItem.id).where(KBItem.title == data["title"], KBItem.deleted_at.is_(None))
            )
            if exists:
                continue
            kb_service.create_item(db, {"type": kb_type, **data}, owner_id)
            created += 1
    for role, pkr, usd in RATE_CARD:
        if not db.scalar(select(RateCard.id).where(RateCard.role == role)):
            db.add(
                RateCard(
                    role=role,
                    rate_pkr=Decimal(pkr),
                    rate_usd=Decimal(usd),
                    notes="[TO CONFIRM] Placeholder rate: enter the real rate card.",
                )
            )
    db.commit()
    return created


# Verified in Phase 1 (see docs/ADAPTERS.md). Hourly Mon-Sat 09:00-18:00 PKT, twice on
# Sunday (D-78).
SOURCES: list[dict[str, Any]] = [
    {
        "module": "tender",
        "name": "Federal PPRA (EPMS)",
        "adapter_key": "ppra_epms",
        "base_url": "https://epms.ppra.gov.pk",
        "config": {"max_pages": 3},
        "schedule_cron": "0 9-18 * * 1-6; 0 6,14 * * 0",
        "rate_limit_seconds": 3,
        "enabled": True,
        "notes": "Federal procuring agencies. Detail pages link the advert and tender documents.",
    },
    {
        "module": "tender",
        "name": "Khyber Pakhtunkhwa PPRA",
        "adapter_key": "kppra",
        "base_url": "https://kppra.gov.pk",
        # Titles are vague ("Tender for works etc"), so the advert is always read.
        "config": {"max_pages": 4, "always_download_documents": True},
        "schedule_cron": "5 9-18 * * 1-6; 5 6,14 * * 0",
        "rate_limit_seconds": 3,
        "enabled": True,
        "notes": "Adverts are often scanned PDFs: OCR (Tesseract eng+urd) is needed.",
    },
]

FINANCE_TYPES = ["bank", "microfinance-bank", "dfi", "exchange-company"]

# Regulatory sources (RW-01, RW-07). Verified 2026-12-12 (docs/ADAPTERS.md): SBP and FMU serve
# their lists to the honest user agent; SECP and FATF answer 403, so they stay disabled (C5).
REGULATORY_SOURCES: list[dict[str, Any]] = [
    {
        "module": "regulatory",
        "name": "SBP circulars",
        "adapter_key": "generic_regulatory:sbp",
        "base_url": "https://www.sbp.org.pk",
        "config": {
            "regulator": "SBP",
            "list_url": "/circulars/index.asp",
            "row_selector": "div.publication-box-new",
            "fields": {
                "title": "h4 a",
                "url": "h4 a::attr(href)",
                "ref_no": "p.mb-3",
                "published_at": "p.date:last-child",
            },
            "fetch_detail": True,
            "detail_attachments": ".related-links a::attr(href)",
            "detail_text": ".circular-body",
            "max_items": 30,
        },
        "schedule_cron": "0 7 * * *",
        "rate_limit_seconds": 3,
        "enabled": True,
        "account_type_slugs": FINANCE_TYPES,
        "sectors": ["banking-fintech"],
        "notes": "All SBP departments' circulars and circular letters, newest first.",
    },
    {
        "module": "regulatory",
        "name": "FMU circulars",
        "adapter_key": "generic_regulatory:fmu",
        "base_url": "https://www.fmu.gov.pk",
        "config": {
            "regulator": "FMU",
            "list_url": "/circulars-notifications/fmu-circulars/",
            "row_selector": "table tr",
            "required_field": "ref_no",
            "required_pattern": "\\d",
            "fields": {
                "ref_no": "td:nth-child(1)",
                "title": "td:nth-child(2) a",
                "url": "td:nth-child(2) a::attr(href)",
                "published_at": "td:nth-child(3)",
            },
            "attachments": "td:nth-child(2) li a::attr(href)",
            "max_items": 15,
        },
        "schedule_cron": "10 7 * * *",
        "rate_limit_seconds": 3,
        "enabled": True,
        "account_type_slugs": [*FINANCE_TYPES, "nbfc", "insurer", "broker"],
        "sectors": ["banking-fintech", "insurance", "capital-markets"],
        "notes": "Each circular links its PDF directly; annexures are kept as extra documents.",
    },
    {
        "module": "regulatory",
        "name": "SECP notifications (blocked: HTTP 403)",
        "adapter_key": "generic_regulatory:secp",
        "base_url": "https://www.secp.gov.pk",
        "config": {"regulator": "SECP", "list_url": "/laws/notifications/", "row_selector": "tr"},
        "schedule_cron": "20 7 * * *",
        "rate_limit_seconds": 3,
        "enabled": False,
        "account_type_slugs": ["nbfc", "insurer", "broker"],
        "sectors": ["capital-markets", "insurance"],
        "notes": "Returns 403 to the honest user agent (2026-12-12). Not worked around (C5); "
        "add SECP notices by hand or ask SECP for access.",
    },
    {
        "module": "regulatory",
        "name": "FATF publications (blocked: HTTP 403)",
        "adapter_key": "generic_regulatory:fatf",
        "base_url": "https://www.fatf-gafi.org",
        "config": {"regulator": "FATF", "list_url": "/en/publications.html", "row_selector": "li"},
        "schedule_cron": "30 7 * * 1",
        "rate_limit_seconds": 3,
        "enabled": False,
        "account_type_slugs": FINANCE_TYPES,
        "sectors": ["banking-fintech"],
        "notes": "Returns 403 to the honest user agent (2026-12-12). Not worked around (C5).",
    },
]


def _regulator(
    key: str,
    name: str,
    base_url: str,
    config: dict[str, Any],
    *,
    types: list[str],
    sectors: list[str],
    minute: int,
    notes: str,
    enabled: bool = True,
) -> dict[str, Any]:
    return {
        "module": "regulatory",
        "name": name,
        "adapter_key": f"generic_regulatory:{key}",
        "base_url": base_url,
        "config": config,
        "schedule_cron": f"{minute} 7 * * *",
        "rate_limit_seconds": 3,
        "enabled": enabled,
        "account_type_slugs": types,
        "sectors": sectors,
        "notes": notes,
    }


# Regulators for the other sectors (RW-08). Pages checked 2026-12-12 (docs/ADAPTERS.md): the
# enabled ones serve their lists to the honest user agent and publish no terms against it.
REGULATORY_SOURCES += [
    _regulator(
        "drap",
        "DRAP regulatory updates",
        "https://www.dra.gov.pk",
        {
            "regulator": "DRAP",
            "list_url": "/category/news_updates/regulatory_updates/",
            "row_selector": "article",
            "fields": {
                "title": "h2.entry-title a",
                "url": "h2.entry-title a::attr(href)",
                "published_at": "time.entry-date.published::attr(datetime)",
                "category": "span.cat-links",
            },
            "fetch_detail": True,
            "detail_text": "div.entry-content",
            "max_items": 15,
        },
        types=["pharma-company"],
        sectors=["healthcare-pharma"],
        minute=40,
        notes="Drug Regulatory Authority of Pakistan.",
    ),
    _regulator(
        "pmdc",
        "PMDC public announcements",
        "https://pmdc.pk",
        {
            "regulator": "PMDC",
            "list_url": "/home/PublicAnnouncement",
            "row_selector": "div.announcements_content",
            "fields": {
                "title": "h1",
                "url": "li a::attr(href)",
                "published_at": "p.postdate",
            },
            "attachments": "li a::attr(href)",
            "max_items": 10,
        },
        types=["hospital", "university"],
        sectors=["healthcare-pharma", "education"],
        minute=45,
        notes="Pakistan Medical and Dental Council.",
    ),
    _regulator(
        "hec",
        "HEC announcements",
        "https://www.hec.gov.pk",
        {
            "regulator": "HEC",
            "list_url": "/english/HECAnnouncements/Pages/Announcements.aspx",
            "row_selector": "li.card.card-info-listing",
            "fields": {"title": "div.desc", "url": "a.read-more-arrow::attr(href)"},
            "fetch_detail": True,
            "detail_text": "div.ms-rtestate-field",
            "max_items": 10,
        },
        types=["university"],
        sectors=["education"],
        minute=50,
        notes="Higher Education Commission. The list shows no dates.",
    ),
    _regulator(
        "nepra",
        "NEPRA news",
        "https://nepra.org.pk",
        {
            "regulator": "NEPRA",
            "list_url": "/news.php",
            "row_selector": "tr",
            "required_field": "published_at",
            "required_pattern": "\\d{2}-\\d{2}-\\d{4}",
            # The date is written once per group of rows, so cells are counted from the end.
            "fields": {
                "published_at": "td:nth-last-child(3)",
                "title": "td:nth-last-child(2)",
                "url": "td:last-child a::attr(href)",
            },
            "carry_down": ["published_at"],
            "attachments": "td:last-child a::attr(href)",
            "max_items": 20,
        },
        types=["utility"],
        sectors=["energy-utilities"],
        minute=55,
        notes="National Electric Power Regulatory Authority.",
    ),
    _regulator(
        "ogra",
        "OGRA public hearing notices",
        "https://www.ogra.org.pk",
        {
            "regulator": "OGRA",
            "list_url": "/public-hearing-notices",
            "row_selector": "li.dd-item",
            "fields": {
                "title": "div.dowload-title p",
                "url": "a.download-pdf::attr(href)",
                "published_at": "div.dowload-title p",
            },
            "attachments": "a.download-pdf::attr(href)",
            "max_items": 10,
        },
        types=["utility"],
        sectors=["energy-utilities"],
        minute=58,
        notes="Oil and Gas Regulatory Authority.",
    ),
    _regulator(
        "pta",
        "PTA notices (blocked: TLS certificate)",
        "https://www.pta.gov.pk",
        {"regulator": "PTA", "list_url": "/", "row_selector": "tr"},
        types=["telecom-operator"],
        sectors=["telecom"],
        minute=25,
        enabled=False,
        notes="The server sends an incomplete certificate chain (2026-12-12), so it cannot be "
        "verified. Verification is not turned off; add PTA notices by hand.",
    ),
    _regulator(
        "moitt",
        "MoITT notifications (blocked: TLS certificate)",
        "https://moitt.gov.pk",
        {"regulator": "MoITT", "list_url": "/", "row_selector": "tr"},
        types=["government-department"],
        sectors=["government", "telecom"],
        minute=35,
        enabled=False,
        notes="Incomplete certificate chain (2026-12-12). Add MoITT notices by hand.",
    ),
    _regulator(
        "fbr",
        "FBR SROs (not crawlable: list needs JavaScript)",
        "https://www.fbr.gov.pk",
        {"regulator": "FBR", "list_url": "/sros", "row_selector": "tr"},
        types=["government-department"],
        sectors=["government"],
        minute=15,
        enabled=False,
        notes="The SRO list is loaded by script (2026-12-12). Add FBR notices by hand.",
    ),
]

# Private-sector signal sources (SG-01). General business news feeds: broad keywords first,
# then the AI decides whether an item is a real signal. Terms checked 2026-12-12.
_NEWS_KEYWORDS = [
    "launch*",
    "expan*",
    "funding",
    "raises",
    "invest*",
    "partner*",
    "digital*",
    "software",
    "platform",
    "app",
    "bank",
    "hospital",
    "universit*",
    "branch*",
    "hiring",
]


def _feed(key: str, name: str, base_url: str, source_name: str) -> dict[str, Any]:
    return {
        "module": "signal",
        "name": name,
        "adapter_key": f"generic_rss:{key}",
        "base_url": base_url,
        "config": {
            "feed_url": "/feed/",
            "signal_type": "growth",
            "source_name": source_name,
            "include_keywords": _NEWS_KEYWORDS,
            "max_items": 20,
        },
        "schedule_cron": "0 8,16 * * *",
        "rate_limit_seconds": 3,
        "enabled": True,
        "notes": "Public RSS feed; only the headline and summary are stored.",
    }


SIGNAL_SOURCES: list[dict[str, Any]] = [
    _feed("propakistani", "ProPakistani news feed", "https://propakistani.pk", "ProPakistani"),
    _feed("techjuice", "TechJuice news feed", "https://www.techjuice.pk", "TechJuice"),
]

ACCOUNTS: list[tuple[str, str, str]] = [
    ("National Bank of Pakistan", "bank", "Karachi"),
    ("Higher Education Commission (HEC)", "autonomous-body", "Islamabad"),
    ("Khyber Pakhtunkhwa Information Technology Board", "government-department", "Peshawar"),
    ("Punjab Information Technology Board", "government-department", "Lahore"),
    ("Federal Board of Revenue", "government-department", "Islamabad"),
]

PKT = ZoneInfo("Asia/Karachi")


def _closing(days: int) -> datetime:
    return datetime.combine(date.today() + timedelta(days=days), time(11, 0), tzinfo=PKT)


SAMPLE_TENDERS: list[dict[str, Any]] = [
    {
        "external_ref": "SAMPLE-001",
        "title": "[SAMPLE] Transaction monitoring and goAML reporting system",
        "agency_name": "National Bank of Pakistan",
        "sectors": ["banking-fintech"],
        "category": "AML/CFT system",
        "closing_days": 12,
        "score": 86,
        "stage": "reviewing",
        "score_reason": "Sample: the scope is an AML transaction monitoring system with goAML "
        "reporting, which matches the AML/CFT capability in the knowledge base.",
        "eligibility": [
            "Registered with SECP and FBR",
            "At least 3 AML/CFT implementations at Pakistani financial institutions",
            "Audited financial statements for the last 3 years",
        ],
        "required_docs": [
            "Company registration certificate (SECP)",
            "National Tax Number (NTN) and sales tax registration (FBR)",
            "Audited financial statements (last 3 years)",
            "Experience letters for similar projects",
            "Bid security",
        ],
    },
    {
        "external_ref": "SAMPLE-002",
        "title": "[SAMPLE] Development of a student admissions and information portal",
        "agency_name": "Higher Education Commission (HEC)",
        "sectors": ["education"],
        "category": "Web portal development",
        "closing_days": 20,
        "score": 74,
        "stage": "new",
        "score_reason": "Sample: web portal development for an education body, close to the "
        "EduCore product and web development capability.",
    },
    {
        "external_ref": "SAMPLE-003",
        "title": "[SAMPLE] Mobile application for citizen services",
        "agency_name": "Khyber Pakhtunkhwa Information Technology Board",
        "sectors": ["government"],
        "category": "Mobile app development",
        "closing_days": 9,
        "score": 63,
        "stage": "new",
        "score_reason": "Sample: mobile app development for a public body; good fit with a "
        "short time to the closing date.",
    },
    {
        "external_ref": "SAMPLE-004",
        "title": "[SAMPLE] Supply of desktop computers and printers",
        "agency_name": "Federal Board of Revenue",
        "sectors": ["government"],
        "category": "IT hardware supply",
        "closing_days": 15,
        "score": 12,
        "stage": "new",
        "score_reason": "Sample: hardware supply only, no software development.",
    },
    {
        "external_ref": "SAMPLE-005",
        "title": "[SAMPLE] Construction of boundary wall",
        "agency_name": "Punjab Information Technology Board",
        "sectors": ["government"],
        "category": "Civil works",
        "closing_days": 30,
        "score": None,
        "stage": "new",
    },
]


def seed_sources(db: Session) -> int:
    created = 0
    for raw in [*SOURCES, *REGULATORY_SOURCES, *SIGNAL_SOURCES]:
        data = dict(raw)
        sectors = data.pop("sectors", [])
        if db.scalar(select(Source.id).where(Source.adapter_key == data["adapter_key"])):
            continue
        source = Source(**data)
        db.add(source)
        db.flush()
        sector_service.set_sectors(db, "source", source.id, sectors)
        created += 1
    db.commit()
    return created


SAMPLE_CONTACTS: list[dict[str, Any]] = [
    {
        "account": "National Bank of Pakistan",
        "name": "SAMPLE Head of Compliance",
        "designation": "Head of Compliance [SAMPLE]",
        "buying_role": "decision_maker",
        "email": "compliance.head@example.com",
        "data_source": "Sample data (not a real person)",
        "consent_status": "business_contact",
    },
    {
        "account": "Higher Education Commission (HEC)",
        "name": "SAMPLE IT Director",
        "designation": "Director IT [SAMPLE]",
        "buying_role": "influencer",
        "email": "it.director@example.com",
        "data_source": "Sample data (not a real person)",
        "consent_status": "unknown",
    },
]


def seed_account_map(db: Session, admin: User | None) -> int:
    """Sample contacts, an opportunity and a task (AM-03, AM-05, AM-06). Names say SAMPLE."""
    if admin is None:
        return 0
    created = 0
    for data in SAMPLE_CONTACTS:
        if contact_service.find_by_email(db, data["email"]):
            continue
        account = account_service.find_by_name(db, data["account"])
        if account is None:
            continue
        payload = {k: v for k, v in data.items() if k != "account"}
        contact_service.create_contact(db, {**payload, "account_id": account.id}, admin)
        created += 1
    nbp = account_service.find_by_name(db, "National Bank of Pakistan")
    title = "[SAMPLE] goAML reporting upgrade"
    if nbp is not None and not db.scalar(select(Opportunity.id).where(Opportunity.title == title)):
        pipeline_service.create_opportunity(
            db,
            {
                "account_id": nbp.id,
                "title": title,
                "stage": "discovery_call",
                "value": Decimal("2500000"),
                "currency": "PKR",
                "source": "regulatory",
                "products": ["AML/CFT compliance system"],
            },
            admin,
        )
        pipeline_service.create_task(
            db,
            {
                "title": "[SAMPLE] Send the discovery call summary",
                "due_at": datetime.now(UTC) + timedelta(days=3),
                "entity_type": "account",
                "entity_id": nbp.id,
            },
            admin,
        )
        created += 2
    return created


def seed_accounts_and_tenders(db: Session) -> int:
    for name, kind, city in ACCOUNTS:
        account_service.find_or_create(db, name, city=city, origin="manual", type_slug=kind)
    db.commit()
    created = 0
    for data in SAMPLE_TENDERS:
        hash_value = tender_service.dedupe_hash(
            source_key="sample",
            external_ref=data["external_ref"],
            title=None,
            agency=None,
            closing_at=None,
        )
        if tender_service.find_by_hash(db, hash_value):
            continue
        score = data.get("score")
        fields = {
            k: data[k] for k in ("external_ref", "title", "agency_name", "category") if data.get(k)
        }
        fields["closing_at"] = _closing(data["closing_days"])
        fields["published_at"] = datetime.now(UTC) - timedelta(days=1)
        fields["eligibility"] = data.get("eligibility", [])
        fields["required_docs"] = data.get("required_docs", [])
        tender = tender_service.create_tender(
            db,
            fields=fields,
            raw_text=f"{data['title']}\nSample tender for demonstration. Not a real notice.",
            source_id=None,
            origin="sample",
            hash_value=hash_value,
        )
        tender.stage = data["stage"]
        tender.score = score
        tender.score_reason = data.get("score_reason")
        tender.is_it_related = score is not None and score >= 30
        tender.ai_status = "done" if score is not None else "filtered_out"
        # Already "alerted" so seeding never sends alerts.
        tender.alerted_at = datetime.now(UTC)
        sector_service.set_sectors(db, "tender", tender.id, data.get("sectors", []))
        tender_service.link_account(db, tender)
        created += 1
    db.commit()
    return created


def main() -> None:
    with get_sessionmaker()() as db:
        generated = seed_admin(db)
        admin = db.scalar(select(User).where(User.email == get_settings().admin_email.lower()))
        created = seed_kb(db, admin.id if admin else None)
        sector_service.ensure_defaults(db)
        sources = seed_sources(db)
        tenders = seed_accounts_and_tenders(db)
        account_map = seed_account_map(db, admin)
    print(
        f"Seed complete: {created} knowledge-base items, {sources} sources, "
        f"{tenders} sample tenders, {account_map} sample account-map records created."
    )
    if generated:
        print("ADMIN_PASSWORD was not set. Generated a one-time admin password:", file=sys.stderr)
        print(f"  {get_settings().admin_email} / {generated}", file=sys.stderr)
        print("Log in and change it now.", file=sys.stderr)


if __name__ == "__main__":
    main()
