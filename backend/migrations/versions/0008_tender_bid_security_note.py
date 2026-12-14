"""Pilot fix: tenders.bid_security_note keeps a bid security given as a percentage or rule
("2% of bid amount"), which does not fit the amount column (TR-04).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-14 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenders", sa.Column("bid_security_note", sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_column("tenders", "bid_security_note")
