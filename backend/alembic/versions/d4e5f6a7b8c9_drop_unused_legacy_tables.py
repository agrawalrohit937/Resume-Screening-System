"""Drop 6 unused legacy tables with zero backend code references.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-12-20
"""
from typing import Sequence, Union

from alembic import op


revision: str = "d4e5f6a7b8c9"
down_revision: Union[str, Sequence[str], None] = "c3d4e5f6a7b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

UNUSED_TABLES = (
    "cron_job_runs",
    "distributed_locks",
    "eeo_responses",
    "job_alert_deliveries",
    "recovery_cases",
    "talent_pool_profiles",
)


def upgrade() -> None:
    for table in UNUSED_TABLES:
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE;")


def downgrade() -> None:
    # Legacy unused tables; no schema restoration required.
    pass
