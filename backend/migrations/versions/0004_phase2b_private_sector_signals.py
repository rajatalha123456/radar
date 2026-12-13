"""Phase 2b: Private-Sector Signals, website checker, Product Lane lead list
(SG-01..SG-07, RW-08, SEC-05)

- signals: the M9 columns of BRD Section 8 (source, url, raw text, likely need, opportunity
  score, reason, opening line, status, dismiss reason) plus AI status, dedupe hash and links;
  account_id becomes nullable (a signal may wait for a company to be linked).
- product_leads: filled from the Signals inbox ("Add to Product Lane list", SG-06).
- accounts: website_check result and time (SG-03).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("signals", "account_id", existing_type=sa.Uuid(), nullable=True)
    cols = [
        sa.Column("source_id", sa.Uuid(), nullable=True),
        sa.Column("origin", sa.String(length=30), server_default="system", nullable=False),
        sa.Column("title", sa.String(length=500), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=True),
        sa.Column("raw_text", sa.Text(), server_default="", nullable=False),
        sa.Column("company_name", sa.String(length=300), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("likely_need", sa.String(length=200), nullable=True),
        sa.Column("opportunity_score", sa.Integer(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("opening_line", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="new", nullable=False),
        sa.Column("dismiss_reason", sa.Text(), nullable=True),
        sa.Column("actioned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actioned_by", sa.Uuid(), nullable=True),
        sa.Column("opportunity_id", sa.Uuid(), nullable=True),
        sa.Column("ai_status", sa.String(length=20), server_default="done", nullable=False),
        sa.Column("ai_error", sa.Text(), nullable=True),
        sa.Column(
            "ai_details",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column("alerted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dedupe_hash", sa.String(length=64), nullable=True),
    ]
    for col in cols:
        op.add_column("signals", col)
    op.create_foreign_key(
        "signals_source_id_fkey", "signals", "sources", ["source_id"], ["id"], ondelete="SET NULL"
    )
    op.create_foreign_key(
        "signals_actioned_by_fkey", "signals", "users", ["actioned_by"], ["id"], ondelete="SET NULL"
    )
    op.create_foreign_key(
        "signals_opportunity_id_fkey",
        "signals",
        "opportunities",
        ["opportunity_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_signals_source_id"), "signals", ["source_id"])
    op.create_index(op.f("ix_signals_opportunity_score"), "signals", ["opportunity_score"])
    op.create_index(op.f("ix_signals_status"), "signals", ["status"])
    op.create_index(op.f("ix_signals_ai_status"), "signals", ["ai_status"])
    op.create_unique_constraint("signals_dedupe_hash_key", "signals", ["dedupe_hash"])

    op.add_column(
        "accounts",
        sa.Column("website_check", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "accounts", sa.Column("website_checked_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "product_leads",
        sa.Column("product_kb_id", sa.Uuid(), nullable=True),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("contact_id", sa.Uuid(), nullable=True),
        sa.Column("fit_score", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="new", nullable=False),
        sa.Column("signal_id", sa.Uuid(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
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
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["contact_id"], ["contacts.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["product_kb_id"], ["kb_items.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["signal_id"], ["signals.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_product_leads_account_id"), "product_leads", ["account_id"])
    op.create_index(op.f("ix_product_leads_created_by"), "product_leads", ["created_by"])
    op.create_index(op.f("ix_product_leads_product_kb_id"), "product_leads", ["product_kb_id"])
    op.create_index(
        "uq_product_leads_product_account",
        "product_leads",
        ["product_kb_id", "account_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("product_leads")
    op.drop_column("accounts", "website_checked_at")
    op.drop_column("accounts", "website_check")
    op.drop_constraint("signals_dedupe_hash_key", "signals", type_="unique")
    for name in ("ai_status", "status", "opportunity_score", "source_id"):
        op.drop_index(op.f(f"ix_signals_{name}"), table_name="signals")
    for fk in ("signals_opportunity_id_fkey", "signals_actioned_by_fkey", "signals_source_id_fkey"):
        op.drop_constraint(fk, "signals", type_="foreignkey")
    for col in (
        "dedupe_hash",
        "alerted_at",
        "ai_details",
        "ai_error",
        "ai_status",
        "opportunity_id",
        "actioned_by",
        "actioned_at",
        "dismiss_reason",
        "status",
        "opening_line",
        "reason",
        "opportunity_score",
        "likely_need",
        "published_at",
        "city",
        "company_name",
        "raw_text",
        "url",
        "title",
        "origin",
        "source_id",
    ):
        op.drop_column("signals", col)
    op.execute("DELETE FROM signals WHERE account_id IS NULL")
    op.alter_column("signals", "account_id", existing_type=sa.Uuid(), nullable=False)
