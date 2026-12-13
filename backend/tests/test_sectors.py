"""Sector configuration (SEC-01..SEC-04) and the Phase 2 data migration.

Acceptance (Section 12): an Admin adds a sector, its keywords and owners in the UI, and the next
crawled tender in that sector alerts those owners with no code change; account types are
editable and existing accounts keep their type after migration.
"""

import json
import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, text

from app.core.db import get_engine
from app.models.accounts import Account
from app.models.core import Notification
from app.services import account_service, sector_service, tender_ai, tender_service
from tests.conftest import BACKEND

ROLES = ["admin", "director", "architect", "bd_executive", "bid_coordinator", "marketing"]


@pytest.mark.parametrize("role", ROLES)
def test_everyone_reads_only_admin_writes(as_role, role) -> None:
    client, _ = as_role(role)
    sectors = client.get("/api/v1/sectors").json()
    assert len(sectors) == 18 and {"slug", "keywords", "owner_ids"} <= set(sectors[0])
    assert len(client.get("/api/v1/account-types").json()) == 28
    resp = client.post("/api/v1/sectors", json={"name": f"Sector {role}", "keywords": ["x"]})
    assert resp.status_code == (201 if role == "admin" else 403)


def test_new_sector_with_keyword_and_owner_alerts_owner(
    as_role, make_user, db, fake_providers
) -> None:
    client, _ = as_role("admin")
    owner = make_user("bd_executive", email="ports.owner@novulabs.net")
    director = make_user("director")
    resp = client.post(
        "/api/v1/sectors",
        json={"name": "Ports and Shipping", "keywords": ["port automation", "terminal operating"]},
    )
    assert resp.status_code == 201, resp.text
    sector = resp.json()
    assert sector["slug"] == "ports-and-shipping"
    owners = client.post(f"/api/v1/sectors/{sector['id']}/owners", json={"user_id": str(owner.id)})
    assert [o["email"] for o in owners.json()] == ["ports.owner@novulabs.net"]

    # The next tender mentioning the keyword is tagged and its alert goes to the owner.
    tender = tender_service.create_tender(
        db,
        fields={
            "title": "Port automation software for the container terminal",
            "agency_name": "Karachi Port Trust",
        },
        raw_text="Supply and implementation of port automation software.",
        source_id=None,
        origin="test",
        hash_value=uuid.uuid4().hex,
    )
    db.commit()
    tags = sector_service.get_sector_tags(db, "tender", tender.id)
    assert {"slug": "ports-and-shipping", "name": "Ports and Shipping", "source": "keyword"} in tags
    fake_providers["gemini"].responses = [
        json.dumps({"is_it_related": True, "reason": "Software.", "confidence": 0.9}),
        json.dumps(
            {
                "procuring_agency": None,
                "title": None,
                "reference_no": None,
                "sector": "ports-and-shipping",
                "category": "Software",
                "publication_date": None,
                "closing_datetime": None,
                "bid_opening_datetime": None,
                "tender_fee": None,
                "bid_security": None,
                "currency": None,
                "procurement_method": None,
                "eligibility_criteria": [],
                "required_documents": [],
                "contact": {},
                "location": None,
            }
        ),
        json.dumps(
            {
                "score": 81,
                "is_it_related": True,
                "category": "Software",
                "matched_capabilities": [],
                "reason": "Fits.",
                "risks": [],
                "confidence": 0.7,
            }
        ),
    ]
    assert tender_ai.process_tender(db, tender.id) == "done"
    alerted = {
        n.user_id
        for n in db.scalars(select(Notification).where(Notification.type == "tender_alert"))
    }
    assert alerted == {owner.id} and director.id not in alerted
    # The extraction prompt listed the new sector from the database (RW-09 / SEC-01).
    extract_prompt = fake_providers["gemini"].calls[1]["prompt"]
    assert "- ports-and-shipping: Ports and Shipping" in extract_prompt

    # Removing the owner sends the next alert to Directors and BD Executives again.
    client.delete(f"/api/v1/sectors/{sector['id']}/owners/{owner.id}")
    users = sector_service.recipients(db, ["ports-and-shipping"])
    assert {u.id for u in users} == {owner.id, director.id}  # owner is also a BD Executive


def test_sector_edit_keeps_slug_and_deactivates(as_role) -> None:
    client, _ = as_role("admin")
    sectors = {s["slug"]: s for s in client.get("/api/v1/sectors").json()}
    media = sectors["media"]
    resp = client.patch(
        f"/api/v1/sectors/{media['id']}",
        json={
            "name": "Media and Publishing",
            "keywords": ["newspaper", "newspaper", " "],
            "is_active": False,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["slug"] == "media" and body["keywords"] == ["newspaper"]
    active = client.get("/api/v1/sectors", params={"active_only": True}).json()
    assert "media" not in {s["slug"] for s in active}
    dup = client.post("/api/v1/sectors", json={"name": "Media and Publishing"})
    assert dup.status_code == 409


def test_account_types_are_editable_and_accounts_keep_type(as_role, db) -> None:
    client, _ = as_role("admin")
    acc = account_service.find_or_create(db, "Alpha Bank", type_slug="bank")
    db.commit()
    created = client.post("/api/v1/account-types", json={"name": "Payment Service Provider"})
    assert created.status_code == 201 and created.json()["slug"] == "payment-service-provider"
    types = {t["slug"]: t for t in client.get("/api/v1/account-types").json()}
    assert types["bank"]["account_count"] == 1
    renamed = client.patch(
        f"/api/v1/account-types/{types['bank']['id']}", json={"name": "Commercial Bank"}
    )
    assert renamed.json()["slug"] == "bank"
    detail = client.get(f"/api/v1/accounts/{acc.id}").json()
    assert detail["type"] == "bank" and detail["type_name"] == "Commercial Bank"


def test_kb_and_tender_sectors_can_be_corrected(as_role, db) -> None:
    client, _ = as_role("admin")
    item = client.post(
        "/api/v1/kb/items",
        json={
            "type": "capability",
            "title": "Port systems",
            "body": "x",
            "sectors": ["logistics-transport"],
        },
    )
    assert item.status_code == 201 and item.json()["sectors"] == ["logistics-transport"]
    bad = client.post(
        "/api/v1/kb/items", json={"type": "capability", "title": "Y", "sectors": ["nope"]}
    )
    assert bad.status_code == 400
    tender = client.post(
        "/api/v1/tenders", json={"title": "Hospital ERP software", "sectors": ["healthcare-pharma"]}
    ).json()
    patched = client.patch(
        f"/api/v1/tenders/{tender['id']}", json={"sectors": ["healthcare-pharma", "government"]}
    ).json()
    tags = sorted((t["slug"], t["source"]) for t in patched["sector_tags"])
    assert tags == [("government", "user"), ("healthcare-pharma", "user")]


# ------------------------------------------------------------------ migration 0003 data
def _alembic() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    return cfg


def test_migration_moves_phase1_data(db) -> None:
    """SEC-02/03/04, D-76/D-77: types, signal kinds, sectors and sector owners are migrated."""
    db.close()
    command.downgrade(_alembic(), "0002")
    try:
        with get_engine().begin() as conn:
            uid = conn.execute(
                text(
                    "INSERT INTO users (id, email, name, password_hash, roles) VALUES "
                    "(gen_random_uuid(), 'owner@novulabs.net', 'Owner', 'x', '{bd_executive}') "
                    "RETURNING id"
                )
            ).scalar()
            acc = conn.execute(
                text(
                    "INSERT INTO accounts (id, name, normalized_name, type) VALUES "
                    "(gen_random_uuid(), 'Kappa MFB', 'kappa mfb', 'microfinance_bank') "
                    "RETURNING id"
                )
            ).scalar()
            conn.execute(
                text(
                    "INSERT INTO signals (id, account_id, kind, summary) VALUES "
                    "(gen_random_uuid(), :a, 'tender', 's')"
                ),
                {"a": acc},
            )
            tid = conn.execute(
                text(
                    "INSERT INTO tenders (id, dedupe_hash, title, sector, ai_fields) VALUES "
                    "(gen_random_uuid(), 'h1', 'T', 'microfinance', '[\"sector\"]') "
                    "RETURNING id"
                )
            ).scalar()
            kid = conn.execute(
                text(
                    "INSERT INTO kb_items (id, type, title, body, sector) VALUES "
                    "(gen_random_uuid(), 'capability', 'K', 'b', '{legal,maritime}') "
                    "RETURNING id"
                )
            ).scalar()
            conn.execute(
                text(
                    "INSERT INTO settings (id, key, value) VALUES (gen_random_uuid(), "
                    "'tender_radar', :v)"
                ),
                {
                    "v": json.dumps(
                        {"sector_owners": {"banking": ["Owner@novulabs.net"]}, "max_attachments": 2}
                    )
                },
            )
    finally:
        command.upgrade(_alembic(), "head")

    with get_engine().begin() as conn:
        slug = conn.execute(
            text(
                "SELECT t.slug FROM accounts a JOIN account_types t ON t.id = a.account_type_id "
                "WHERE a.id = :a"
            ),
            {"a": acc},
        ).scalar()
        assert slug == "microfinance-bank"  # existing accounts keep their type
        assert conn.execute(text("SELECT signal_type FROM signals")).scalar() == "tender"
        cols = {
            r[0]
            for r in conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'signals'"
                )
            )
        }
        assert "kind" not in cols
        tender_tags = conn.execute(
            text(
                "SELECT s.slug, e.source FROM entity_sectors e "
                "JOIN sectors s ON s.id = e.sector_id "
                "WHERE e.entity_id = :t"
            ),
            {"t": tid},
        ).all()
        assert tender_tags == [("banking-fintech", "ai")]
        kb_tags = (
            conn.execute(
                text(
                    "SELECT s.slug FROM entity_sectors e JOIN sectors s ON s.id = e.sector_id "
                    "WHERE e.entity_id = :k"
                ),
                {"k": kid},
            )
            .scalars()
            .all()
        )
        assert kb_tags == ["legal-professional"]
        kw = conn.execute(text("SELECT keywords FROM kb_items WHERE id = :k"), {"k": kid}).scalar()
        assert "maritime" in kw  # an unknown old sector is kept as a keyword
        owner = conn.execute(
            text(
                "SELECT o.user_id FROM sector_owners o JOIN sectors s ON s.id = o.sector_id "
                "WHERE s.slug = 'banking-fintech'"
            )
        ).scalar()
        assert owner == uid
        value = conn.execute(text("SELECT value FROM settings WHERE key = 'tender_radar'")).scalar()
        assert "sector_owners" not in value and value["max_attachments"] == 2
    assert db.scalar(select(Account.id).where(Account.id == acc)) == acc
