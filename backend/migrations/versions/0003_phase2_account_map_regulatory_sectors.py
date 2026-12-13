"""Phase 2: Account Map, Regulatory Watch and sector configuration
(AM-01..AM-11, RW-01..RW-07, RW-09, SEC-01..SEC-04)

Data moves (D-76, D-77, D-78, D-81):
- seed sectors and account types; accounts.type -> accounts.account_type_id;
- signals.kind -> signals.signal_type;
- tenders.sector and kb_items.sector -> entity_sectors (unknown KB values kept as keywords);
- settings tender_radar.sector_owners -> sector_owners;
- sources on the old default schedule -> hourly Mon-Sat 09:00-18:00, twice on Sundays.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-12
"""

import json
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from app.services.reference_data import (
    ACCOUNT_TYPES,
    OLD_ACCOUNT_TYPE_MAP,
    OLD_SECTOR_MAP,
    SECTORS,
)

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_SCHEDULE = "0 6,14 * * *"
NEW_SCHEDULE = "0 9-18 * * 1-6; 0 6,14 * * 0"


def _base() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    ]


def _main() -> list[sa.Column]:  # type: ignore[type-arg]
    return [
        sa.Column("owner_id", sa.Uuid(), nullable=True),
        sa.Column("tags", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="SET NULL"),
    ]


def _index(table: str, *cols: str, unique: bool = False) -> None:
    op.create_index(f"ix_{table}_{'_'.join(cols)}", table, list(cols), unique=unique)


def upgrade() -> None:
    conn = op.get_bind()

    # ------------------------------------------------------------ sector configuration
    op.create_table(
        "sectors",
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("keywords", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        *_base(),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("slug"),
    )
    _index("sectors", "created_by")
    op.create_table(
        "sector_owners",
        sa.Column("sector_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(["sector_id"], ["sectors.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("sector_id", "user_id", name="uq_sector_owner"),
    )
    _index("sector_owners", "sector_id")
    _index("sector_owners", "user_id")
    _index("sector_owners", "created_by")
    op.create_table(
        "account_types",
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("slug", sa.String(80), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        *_base(),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("slug"),
    )
    _index("account_types", "created_by")
    op.create_table(
        "entity_sectors",
        sa.Column("entity_type", sa.String(30), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=False),
        sa.Column("sector_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(10), server_default="user", nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(["sector_id"], ["sectors.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("entity_type", "entity_id", "sector_id", name="uq_entity_sector"),
    )
    op.create_index("ix_entity_sectors_entity", "entity_sectors", ["entity_type", "entity_id"])
    _index("entity_sectors", "sector_id")
    _index("entity_sectors", "created_by")

    sectors_t = sa.table(
        "sectors",
        sa.column("id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("slug", sa.String()),
        sa.column("description", sa.Text()),
        sa.column("keywords", postgresql.ARRAY(sa.String())),
    )
    sector_ids = {str(s["slug"]): uuid.uuid4() for s in SECTORS}
    op.bulk_insert(
        sectors_t,
        [
            {
                "id": sector_ids[str(s["slug"])],
                "name": s["name"],
                "slug": s["slug"],
                "description": s["description"],
                "keywords": s["keywords"],
            }
            for s in SECTORS
        ],
    )
    types_t = sa.table(
        "account_types",
        sa.column("id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("slug", sa.String()),
    )
    type_ids = {slug: uuid.uuid4() for slug, _ in ACCOUNT_TYPES}
    op.bulk_insert(
        types_t,
        [{"id": type_ids[slug], "name": name, "slug": slug} for slug, name in ACCOUNT_TYPES],
    )

    # ------------------------------------------------------------ accounts and signals
    op.add_column("accounts", sa.Column("account_type_id", sa.Uuid(), nullable=True))
    op.add_column(
        "accounts", sa.Column("confidential", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column("accounts", sa.Column("notes", sa.Text(), nullable=True))
    op.add_column("accounts", sa.Column("merged_into_id", sa.Uuid(), nullable=True))
    op.add_column(
        "accounts", sa.Column("next_best_action_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_foreign_key(
        "fk_accounts_account_type_id",
        "accounts",
        "account_types",
        ["account_type_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_accounts_merged_into_id",
        "accounts",
        "accounts",
        ["merged_into_id"],
        ["id"],
        ondelete="SET NULL",
    )
    _index("accounts", "account_type_id")
    for old, new in OLD_ACCOUNT_TYPE_MAP.items():
        conn.execute(
            sa.text("UPDATE accounts SET account_type_id = :tid WHERE type = :old"),
            {"tid": type_ids[new], "old": old},
        )
    conn.execute(
        sa.text("UPDATE accounts SET account_type_id = :tid WHERE account_type_id IS NULL"),
        {"tid": type_ids["other"]},
    )
    op.drop_index("ix_accounts_type", table_name="accounts")
    op.drop_column("accounts", "type")

    op.add_column("signals", sa.Column("signal_type", sa.String(30), nullable=True))
    conn.execute(sa.text("UPDATE signals SET signal_type = kind"))
    op.alter_column("signals", "signal_type", nullable=False)
    op.drop_column("signals", "kind")
    _index("signals", "signal_type")

    # ------------------------------------------------------------ sectors on existing records
    rows = conn.execute(
        sa.text("SELECT id, sector, ai_fields FROM tenders WHERE sector IS NOT NULL")
    )
    links = []
    for tender_id, sector, ai_fields in rows:
        slug = OLD_SECTOR_MAP.get(sector, "other")
        source = "ai" if "sector" in (ai_fields or []) else "user"
        links.append(("tender", tender_id, sector_ids[slug], source))
    rows = conn.execute(sa.text("SELECT id, sector, keywords FROM kb_items"))
    by_name = {str(s["name"]).lower(): str(s["slug"]) for s in SECTORS}
    for item_id, values, keywords in rows:
        unknown = []
        seen: set[str] = set()
        for value in values or []:
            key = value.strip().lower()
            slug = OLD_SECTOR_MAP.get(key) or (key if key in sector_ids else by_name.get(key))
            if slug is None:
                unknown.append(value)
            elif slug not in seen:
                seen.add(slug)
                links.append(("kb_item", item_id, sector_ids[slug], "user"))
        if unknown:  # keep free-text sectors as keywords rather than lose them
            conn.execute(
                sa.text("UPDATE kb_items SET keywords = :kw WHERE id = :id"),
                {"kw": list(keywords or []) + unknown, "id": item_id},
            )
    es = sa.table(
        "entity_sectors",
        sa.column("id", sa.Uuid()),
        sa.column("entity_type", sa.String()),
        sa.column("entity_id", sa.Uuid()),
        sa.column("sector_id", sa.Uuid()),
        sa.column("source", sa.String()),
    )
    if links:
        op.bulk_insert(
            es,
            [
                {
                    "id": uuid.uuid4(),
                    "entity_type": t,
                    "entity_id": i,
                    "sector_id": s,
                    "source": src,
                }
                for t, i, s, src in links
            ],
        )
    op.drop_index("ix_tenders_sector", table_name="tenders")
    op.drop_column("tenders", "sector")
    op.drop_column("kb_items", "sector")

    # ------------------------------------------------------------ sector owners (D-77)
    row = conn.execute(sa.text("SELECT id, value FROM settings WHERE key = 'tender_radar'")).first()
    if row is not None:
        value = row[1] if isinstance(row[1], dict) else json.loads(row[1])
        owners = value.pop("sector_owners", None) or {}
        pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
        for old_sector, emails in owners.items():
            slug = OLD_SECTOR_MAP.get(old_sector, old_sector)
            if slug not in sector_ids:
                continue
            for email in emails or []:
                user = conn.execute(
                    sa.text("SELECT id FROM users WHERE lower(email) = lower(:e)"), {"e": email}
                ).first()
                if user is not None:
                    pairs.add((sector_ids[slug], user[0]))
        for sector_id, user_id in pairs:
            conn.execute(
                sa.text("INSERT INTO sector_owners (id, sector_id, user_id) VALUES (:id, :s, :u)"),
                {"id": uuid.uuid4(), "s": sector_id, "u": user_id},
            )
        conn.execute(
            sa.text("UPDATE settings SET value = CAST(:v AS jsonb) WHERE id = :id"),
            {"v": json.dumps(value), "id": row[0]},
        )

    # ------------------------------------------------------------ sources (D-78, RW-07)
    op.add_column(
        "sources",
        sa.Column(
            "account_type_slugs", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False
        ),
    )
    conn.execute(
        sa.text(
            "UPDATE sources SET schedule_cron = :new "
            "WHERE module = 'tender' AND schedule_cron = :old"
        ),
        {"new": NEW_SCHEDULE, "old": OLD_SCHEDULE},
    )

    # ------------------------------------------------------------ mailboxes (AM-09)
    op.create_table(
        "mailboxes",
        sa.Column("email", sa.String(320), nullable=False),
        sa.Column("imap_host", sa.String(200), nullable=True),
        sa.Column("imap_port", sa.Integer(), server_default="993", nullable=False),
        sa.Column("smtp_host", sa.String(200), nullable=True),
        sa.Column("smtp_port", sa.Integer(), server_default="587", nullable=False),
        sa.Column("username", sa.String(320), nullable=False),
        sa.Column("secret_ref", sa.String(100), nullable=False),
        sa.Column(
            "folders", postgresql.ARRAY(sa.String()), server_default="{INBOX}", nullable=False
        ),
        sa.Column("daily_limit", sa.Integer(), server_default="40", nullable=False),
        sa.Column("sent_today", sa.Integer(), server_default="0", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("log_emails", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("state", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("last_polled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        *_base(),
        sa.UniqueConstraint("email"),
    )
    _index("mailboxes", "created_by")

    # ------------------------------------------------------------ Account Map
    op.create_table(
        "contacts",
        sa.Column("account_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("designation", sa.String(200), nullable=True),
        sa.Column("buying_role", sa.String(20), nullable=True),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("phone", sa.String(60), nullable=True),
        sa.Column("data_source", sa.String(200), nullable=False),
        sa.Column(
            "consent_status", sa.String(20), server_default="business_contact", nullable=False
        ),
        sa.Column("do_not_contact", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        *_main(),
        *_base(),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["merged_into_id"], ["contacts.id"], ondelete="SET NULL"),
    )
    for col in ("account_id", "email", "owner_id", "created_by"):
        _index("contacts", col)

    op.create_table(
        "interactions",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(20), nullable=False),
        sa.Column("direction", sa.String(10), nullable=True),
        sa.Column("subject", sa.String(500), nullable=True),
        sa.Column("body", sa.Text(), server_default="", nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("external_message_id", sa.String(500), nullable=True),
        sa.Column("mailbox_id", sa.Uuid(), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mailbox_id"], ["mailboxes.id"], ondelete="SET NULL"),
    )
    for col in ("account_id", "contact_id", "external_message_id", "created_by"):
        _index("interactions", col)
    op.create_index(
        "ix_interactions_account_occurred", "interactions", ["account_id", "occurred_at"]
    )

    op.create_table(
        "opportunities",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("primary_contact_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("stage", sa.String(20), server_default="lead", nullable=False),
        sa.Column("value", sa.Numeric(16, 2), nullable=True),
        sa.Column("currency", sa.String(3), server_default="PKR", nullable=False),
        sa.Column("probability", sa.Integer(), nullable=True),
        sa.Column("expected_close", sa.Date(), nullable=True),
        sa.Column("source", sa.String(20), nullable=True),
        sa.Column("products", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False),
        sa.Column("lost_reason", sa.Text(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("position", sa.Integer(), server_default="0", nullable=False),
        sa.Column("confidential", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("ref_type", sa.String(40), nullable=True),
        sa.Column("ref_id", sa.Uuid(), nullable=True),
        *_main(),
        *_base(),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["primary_contact_id"], ["contacts.id"], ondelete="SET NULL"),
    )
    for col in ("account_id", "stage", "source", "owner_id", "created_by"):
        _index("opportunities", col)

    op.create_table(
        "tasks",
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("priority", sa.String(10), server_default="normal", nullable=False),
        sa.Column("status", sa.String(10), server_default="open", nullable=False),
        sa.Column("assignee_id", sa.Uuid(), nullable=True),
        sa.Column("entity_type", sa.String(30), nullable=True),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_base(),
        sa.ForeignKeyConstraint(["assignee_id"], ["users.id"], ondelete="SET NULL"),
    )
    for col in ("due_at", "status", "assignee_id", "created_by"):
        _index("tasks", col)
    op.create_index("ix_tasks_entity", "tasks", ["entity_type", "entity_id"])

    # ------------------------------------------------------------ Regulatory Watch
    op.create_table(
        "regulatory_items",
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("regulator", sa.String(60), nullable=False),
        sa.Column("ref_no", sa.String(200), nullable=True),
        sa.Column("title", sa.String(1000), nullable=False),
        sa.Column("url", sa.String(1000), nullable=True),
        sa.Column("dedupe_hash", sa.String(64), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("file_id", sa.Uuid(), nullable=True),
        sa.Column("raw_text", sa.Text(), server_default="", nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column(
            "affected_entity_types",
            postgresql.ARRAY(sa.String()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("deadlines", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("opportunity_score", sa.Integer(), nullable=True),
        sa.Column(
            "matched_kb_ids", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False
        ),
        sa.Column("ai_details", postgresql.JSONB(), server_default="{}", nullable=False),
        sa.Column("ai_status", sa.String(20), server_default="pending", nullable=False),
        sa.Column("ai_error", sa.Text(), nullable=True),
        sa.Column("ai_fields", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("corrected_fields", postgresql.JSONB(), server_default="[]", nullable=False),
        sa.Column("advisory_draft", sa.Text(), nullable=True),
        sa.Column("linkedin_draft", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), server_default="new", nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tasks_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("origin", sa.String(100), server_default="manual", nullable=False),
        *_main(),
        *_base(),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["file_id"], ["files.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("dedupe_hash"),
    )
    for col in (
        "source_id",
        "regulator",
        "published_at",
        "opportunity_score",
        "ai_status",
        "status",
        "owner_id",
        "created_by",
    ):
        _index("regulatory_items", col)

    op.create_table(
        "regulatory_impacts",
        sa.Column("regulatory_item_id", sa.Uuid(), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("matched_by", sa.String(20), server_default="account_type", nullable=False),
        *_base(),
        sa.ForeignKeyConstraint(
            ["regulatory_item_id"], ["regulatory_items.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["task_id"], ["tasks.id"], ondelete="SET NULL"),
        sa.UniqueConstraint("regulatory_item_id", "account_id", name="uq_regulatory_impact"),
    )
    for col in ("regulatory_item_id", "account_id", "created_by"):
        _index("regulatory_impacts", col)


def downgrade() -> None:
    conn = op.get_bind()
    op.drop_table("regulatory_impacts")
    op.drop_table("regulatory_items")
    op.drop_table("tasks")
    op.drop_table("opportunities")
    op.drop_table("interactions")
    op.drop_table("contacts")
    op.drop_table("mailboxes")
    conn.execute(
        sa.text("UPDATE sources SET schedule_cron = :old WHERE schedule_cron = :new"),
        {"new": NEW_SCHEDULE, "old": OLD_SCHEDULE},
    )
    op.drop_column("sources", "account_type_slugs")

    reverse_sector = {}
    for old, new in OLD_SECTOR_MAP.items():
        reverse_sector.setdefault(new, old)
    op.add_column("tenders", sa.Column("sector", sa.String(40), nullable=True))
    op.create_index("ix_tenders_sector", "tenders", ["sector"])
    op.add_column(
        "kb_items",
        sa.Column("sector", postgresql.ARRAY(sa.String()), server_default="{}", nullable=False),
    )
    rows = conn.execute(
        sa.text(
            "SELECT es.entity_type, es.entity_id, s.slug FROM entity_sectors es "
            "JOIN sectors s ON s.id = es.sector_id WHERE es.entity_type IN ('tender', 'kb_item')"
        )
    )
    for entity_type, entity_id, slug in rows:
        old = reverse_sector.get(slug, "other")
        if entity_type == "tender":
            conn.execute(
                sa.text("UPDATE tenders SET sector = :s WHERE id = :id AND sector IS NULL"),
                {"s": old, "id": entity_id},
            )
        else:
            conn.execute(
                sa.text("UPDATE kb_items SET sector = array_append(sector, :s) WHERE id = :id"),
                {"s": old, "id": entity_id},
            )

    op.add_column("signals", sa.Column("kind", sa.String(30), nullable=True))
    conn.execute(sa.text("UPDATE signals SET kind = signal_type"))
    op.alter_column("signals", "kind", nullable=False)
    op.drop_index("ix_signals_signal_type", table_name="signals")
    op.drop_column("signals", "signal_type")

    reverse_type = {new: old for old, new in OLD_ACCOUNT_TYPE_MAP.items()}
    op.add_column(
        "accounts", sa.Column("type", sa.String(40), server_default="other", nullable=False)
    )
    op.create_index("ix_accounts_type", "accounts", ["type"])
    rows = conn.execute(
        sa.text(
            "SELECT a.id, t.slug FROM accounts a JOIN account_types t ON t.id = a.account_type_id"
        )
    )
    for account_id, slug in rows:
        conn.execute(
            sa.text("UPDATE accounts SET type = :t WHERE id = :id"),
            {"t": reverse_type.get(slug, "other"), "id": account_id},
        )
    op.drop_index("ix_accounts_account_type_id", table_name="accounts")
    op.drop_constraint("fk_accounts_merged_into_id", "accounts", type_="foreignkey")
    op.drop_constraint("fk_accounts_account_type_id", "accounts", type_="foreignkey")
    for col in (
        "next_best_action_at",
        "merged_into_id",
        "notes",
        "confidential",
        "account_type_id",
    ):
        op.drop_column("accounts", col)

    op.drop_table("entity_sectors")
    op.drop_table("account_types")
    op.drop_table("sector_owners")
    op.drop_table("sectors")
