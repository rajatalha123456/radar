"""Pilot support (docs/NEXT-STEPS.md): feedback (ENG-03), page views for the usage report
(ENG-04) and the first contact on an inquiry (ENG-05).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-15 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _base() -> list[sa.Column]:
    return [
        sa.Column("id", sa.Uuid(), primary_key=True),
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
        sa.Column(
            "created_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "feedback",
        *_base(),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("kind", sa.String(20), nullable=False, server_default="problem"),
        sa.Column("page_url", sa.String(500), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column(
            "screenshot_file_id",
            sa.Uuid(),
            sa.ForeignKey("files.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("user_agent", sa.String(300), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="new", index=True),
        sa.Column("admin_note", sa.Text(), nullable=True),
    )
    op.create_table(
        "page_views",
        *_base(),
        sa.Column(
            "user_id",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("path", sa.String(300), nullable=False),
        sa.Column("entity_id", sa.Uuid(), nullable=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, index=True),
    )
    op.create_index("ix_page_views_user_at", "page_views", ["user_id", "at"])
    op.add_column("inquiries", sa.Column("first_contact_at", sa.DateTime(timezone=True)))
    op.add_column(
        "inquiries",
        sa.Column(
            "first_contact_by",
            sa.Uuid(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("inquiries", "first_contact_by")
    op.drop_column("inquiries", "first_contact_at")
    op.drop_index("ix_page_views_user_at", table_name="page_views")
    op.drop_table("page_views")
    op.drop_table("feedback")
