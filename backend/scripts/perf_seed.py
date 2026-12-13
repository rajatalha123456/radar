"""NFR-09: fill a SEPARATE database with production-sized data for the performance check.

50,000 tenders and 20,000 contacts (the BRD targets), plus accounts, opportunities,
regulatory items, signals, tasks and sector tags in proportion. Never touches the real
database: it uses PERF_DATABASE_URL, default = DATABASE_URL with the database `novu_perf`.

    .venv/bin/python scripts/perf_seed.py          # then: scripts/perf_check.py
"""

import os
import random
import secrets
import sys
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))
# The perf admin never logs in with a password: perf_check.py signs a session for it.
os.chdir(BACKEND)

TENDERS = 50_000
CONTACTS = 20_000
ACCOUNTS = 8_000
OPPORTUNITIES = 3_000
REGULATORY = 5_000
SIGNALS = 10_000
TASKS = 5_000
PERF_ADMIN = "perf-admin@novulabs.net"


def perf_url() -> str:
    if url := os.environ.get("PERF_DATABASE_URL"):
        return url
    base = os.environ.get("DATABASE_URL")
    env_file = BACKEND / ".env"
    if not base and env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATABASE_URL="):
                base = line.split("=", 1)[1].strip()
    if not base:
        sys.exit("Set DATABASE_URL or PERF_DATABASE_URL")
    return base.rsplit("/", 1)[0] + "/novu_perf"


def ensure_database(url: str) -> None:
    from sqlalchemy import create_engine, text

    name = url.rsplit("/", 1)[1]
    if name in {"novu", "postgres"}:
        sys.exit(f"Refusing to fill '{name}': use a separate perf database")
    admin = create_engine(url.rsplit("/", 1)[0] + "/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if not conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": name}):
            conn.execute(text(f'CREATE DATABASE "{name}"'))
            print(f"created database {name}")
    admin.dispose()


WORDS = [
    "Supply",
    "Installation",
    "Development",
    "Maintenance",
    "Procurement",
    "Hiring",
    "Provision",
    "Upgrade",
    "Software",
    "ERP",
    "Mobile",
    "Application",
    "Web",
    "Portal",
    "Network",
    "Servers",
    "Cloud",
    "Hosting",
    "Data",
    "Centre",
    "CCTV",
    "Biometric",
    "Attendance",
    "HMIS",
    "LMS",
    "Website",
    "Cybersecurity",
    "Firewall",
    "Licenses",
    "Laptops",
    "Printers",
    "Furniture",
    "Vehicles",
    "Civil",
    "Works",
    "Road",
    "Construction",
    "Medicines",
    "Stationery",
    "Consultancy",
    "Audit",
    "Training",
    "Digitisation",
    "Records",
    "Automation",
    "Dashboard",
    "GIS",
    "Survey",
]
AGENCIES = [
    f"{p} {d}"
    for p in ("Punjab", "Sindh", "KP", "Balochistan", "Federal", "ICT", "AJK", "GB")
    for d in (
        "Health Department",
        "IT Board",
        "Education Department",
        "Revenue Authority",
        "Police",
        "Irrigation Department",
        "Local Government",
        "Finance Department",
        "University",
        "Hospital",
        "Water Board",
        "Transport Authority",
    )
]
CITIES = ("Lahore", "Karachi", "Islamabad", "Peshawar", "Quetta", "Multan", "Faisalabad")


def title(rng: random.Random) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 9)))


def batches(rows: list[dict[str, Any]], size: int = 5000) -> Iterator[list[dict[str, Any]]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def main() -> None:
    url = perf_url()
    ensure_database(url)
    os.environ["DATABASE_URL"] = url

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import func, insert, select, text

    command.upgrade(Config(str(BACKEND / "alembic.ini")), "head")

    from app.core.db import get_sessionmaker
    from app.core.security import hash_password
    from app.models.accounts import Account, Contact, Opportunity, Signal, Task
    from app.models.core import User
    from app.models.regulatory import RegulatoryItem
    from app.models.sectors import EntitySector, Sector
    from app.models.tenders import STAGES, Tender
    from app.services import sector_service

    rng = random.Random(42)  # noqa: S311 - repeatable test data, not security
    now = datetime.now(UTC)
    with get_sessionmaker()() as db:
        sector_service.ensure_defaults(db)
        if not db.scalar(select(User).where(User.email == PERF_ADMIN)):
            db.add(
                User(
                    email=PERF_ADMIN,
                    name="Perf Admin",
                    roles=["admin"],
                    password_hash=hash_password(secrets.token_urlsafe(32)),
                )
            )
            db.commit()
        have = db.scalar(select(func.count()).select_from(Tender)) or 0
        if have >= TENDERS:
            print(f"perf database already holds {have} tenders; nothing to do")
            return
        sector_ids = list(db.scalars(select(Sector.id)))
        started = time.monotonic()

        tenders = []
        for i in range(TENDERS):
            created = now - timedelta(minutes=rng.randint(0, 365 * 24 * 60))
            tenders.append(
                {
                    "id": uuid.uuid4(),
                    "title": title(rng),
                    "agency_name": rng.choice(AGENCIES),
                    "dedupe_hash": f"perf-{i:06d}",
                    "reference_no": f"REF-{i:06d}",
                    "created_at": created,
                    "published_at": created,
                    "closing_at": created + timedelta(days=rng.randint(7, 45)),
                    "is_it_related": rng.random() < 0.4,
                    "score": rng.randint(0, 100),
                    "stage": rng.choices(STAGES, weights=(70, 8, 4, 4, 4, 2, 3, 1, 4))[0],
                    "ai_status": "done",
                    "origin": "perf",
                    "raw_text": "",
                    "location": rng.choice(CITIES),
                }
            )
        for chunk in batches(tenders):
            db.execute(insert(Tender), chunk)
        if sector_ids:
            tags = [
                {
                    "entity_type": "tender",
                    "entity_id": t["id"],
                    "sector_id": rng.choice(sector_ids),
                    "source": "keyword",
                }
                for t in tenders
            ]
            for chunk in batches(tags):
                db.execute(insert(EntitySector), chunk)
        db.commit()
        print(f"{TENDERS} tenders in {time.monotonic() - started:.0f} s")

        accounts = [
            {
                "id": uuid.uuid4(),
                "name": f"{rng.choice(AGENCIES)} {i}",
                "normalized_name": f"perf account {i}",
                "city": rng.choice(CITIES),
                "status": rng.choice(("prospect", "active_client", "partner")),
                "warmth_score": rng.randint(0, 100),
                "origin": "perf",
            }
            for i in range(ACCOUNTS)
        ]
        for chunk in batches(accounts):
            db.execute(insert(Account), chunk)
        contacts = [
            {
                "name": f"Contact {i}",
                "designation": rng.choice(("CIO", "IT Manager", "Director")),
                "account_id": rng.choice(accounts)["id"],
                "email": f"contact{i}@example.pk",
                "data_source": "perf seed",
                "consent_status": "business_contact",
            }
            for i in range(CONTACTS)
        ]
        for chunk in batches(contacts):
            db.execute(insert(Contact), chunk)
        opps = [
            {
                "account_id": rng.choice(accounts)["id"],
                "title": title(rng)[:300],
                "stage": rng.choice(
                    (
                        "lead",
                        "discovery_call",
                        "nda_signed",
                        "proposal",
                        "negotiation",
                        "won",
                        "lost",
                    )
                ),
                "value": Decimal(rng.randint(1, 500)) * 100_000,
                "currency": rng.choice(("PKR", "USD")),
                "source": rng.choice(("inbound", "tender", "regulatory", "signal", "referral")),
            }
            for _ in range(OPPORTUNITIES)
        ]
        db.execute(insert(Opportunity), opps)
        regs = [
            {
                "regulator": rng.choice(("SBP", "SECP", "PTA", "DRAP", "NEPRA", "OGRA")),
                "title": title(rng),
                "dedupe_hash": f"perf-reg-{i}",
                "opportunity_score": rng.randint(0, 100),
                "status": "new",
                "ai_status": "done",
                "created_at": now - timedelta(days=rng.randint(0, 365)),
                "origin": "perf",
            }
            for i in range(REGULATORY)
        ]
        db.execute(insert(RegulatoryItem), regs)
        signals = [
            {
                "signal_type": rng.choice(("hiring", "news", "website", "growth")),
                "title": title(rng),
                "company_name": f"Company {i % 3000}",
                "city": rng.choice(CITIES),
                "opportunity_score": rng.randint(0, 100),
                "status": "new",
                "ai_status": "done",
                "dedupe_hash": f"perf-sig-{i}",
                "created_at": now - timedelta(days=rng.randint(0, 365)),
            }
            for i in range(SIGNALS)
        ]
        for chunk in batches(signals):
            db.execute(insert(Signal), chunk)
        tasks = [
            {
                "title": title(rng)[:300],
                "status": rng.choice(("open", "done")),
                "due_at": now + timedelta(days=rng.randint(-30, 60)),
            }
            for _ in range(TASKS)
        ]
        db.execute(insert(Task), tasks)
        db.commit()
        db.execute(text("ANALYZE"))
        db.commit()
    print(
        f"perf seed done in {time.monotonic() - started:.0f} s: {TENDERS} tenders, "
        f"{CONTACTS} contacts, {ACCOUNTS} accounts, {OPPORTUNITIES} opportunities, "
        f"{REGULATORY} regulatory items, {SIGNALS} signals, {TASKS} tasks"
    )


if __name__ == "__main__":
    main()
