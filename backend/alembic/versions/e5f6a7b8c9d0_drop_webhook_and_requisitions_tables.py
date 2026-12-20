"""Drop unused webhook_subscriptions and requisitions tables.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-20
"""
from typing import Sequence, Union

from alembic import op


revision: str = "e5f6a7b8c9d0"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS webhook_subscriptions CASCADE;")
    op.execute("DROP TABLE IF EXISTS requisitions CASCADE;")
    op.execute("DROP TABLE IF EXISTS revoked_tokens CASCADE;")


def downgrade() -> None:
    # Legacy unused tables; no schema restoration required.
    pass
