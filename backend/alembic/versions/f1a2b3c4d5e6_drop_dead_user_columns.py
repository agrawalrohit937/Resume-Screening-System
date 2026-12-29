"""Drop dead columns (roles, google_picture, trusted_devices, auth_method) from users.

Revision ID: f1a2b3c4d5e6
Revises: e5f6a7b8c9d0
Create Date: 2026-12-29
"""
from typing import Sequence, Union

from alembic import op


revision: str = "f1a2b3c4d5e6"
down_revision: Union[str, Sequence[str], None] = "e5f6a7b8c9d0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE users
          DROP COLUMN IF EXISTS roles,
          DROP COLUMN IF EXISTS google_picture,
          DROP COLUMN IF EXISTS trusted_devices,
          DROP COLUMN IF EXISTS auth_method;
        """
    )


def downgrade() -> None:
    pass
