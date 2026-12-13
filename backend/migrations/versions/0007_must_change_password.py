"""Review fix: users.must_change_password (first admin and Admin-set passwords are replaced at
first login).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-13 12:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "must_change_password", sa.Boolean(), server_default=sa.text("false"), nullable=False
        ),
    )
    # Users who never logged in still have the password someone else chose for them.
    op.execute("UPDATE users SET must_change_password = true WHERE last_login_at IS NULL")


def downgrade() -> None:
    op.drop_column("users", "must_change_password")
