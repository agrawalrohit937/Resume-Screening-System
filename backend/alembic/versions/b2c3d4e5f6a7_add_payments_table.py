"""Create payments table, backfill & deduplicate users.payment_history, then drop old column.

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-20
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("order_id", sa.String(length=128), nullable=False, index=True),
        sa.Column("payment_id", sa.String(length=128), unique=True, nullable=True, index=True),
        sa.Column("plan", sa.String(length=100), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(length=10), nullable=False, server_default="INR"),
        sa.Column("duration", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="paid"),
        sa.Column("source", sa.String(length=50), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), index=True),
    )

    # Backfill existing payment_history JSONB into normalized payments table (deduplicating by payment_id)
    op.execute(
        """
        INSERT INTO payments (
            id, user_id, order_id, payment_id, plan, amount, currency,
            duration, status, source, reason, feedback, created_at
        )
        SELECT
            gen_random_uuid()::text,
            u.id,
            COALESCE(elem->>'order_id', 'legacy_order'),
            CASE
                WHEN elem->>'payment_id' IS NULL OR elem->>'payment_id' IN ('', 'cancelled') THEN NULL
                ELSE elem->>'payment_id'
            END,
            COALESCE(elem->>'plan', 'Unknown'),
            COALESCE(NULLIF(elem->>'amount', '')::double precision, 0),
            'INR',
            elem->>'duration',
            COALESCE(elem->>'status', 'paid'),
            elem->>'source',
            elem->>'reason',
            elem->>'feedback',
            COALESCE(NULLIF(elem->>'date', '')::timestamptz, now())
        FROM users u,
             jsonb_array_elements(COALESCE(u.payment_history, '[]'::jsonb)) AS elem
        WHERE jsonb_typeof(COALESCE(u.payment_history, '[]'::jsonb)) = 'array'
        ON CONFLICT (payment_id) DO NOTHING;
        """
    )

    op.drop_column("users", "payment_history")


def downgrade() -> None:
    op.add_column("users", sa.Column("payment_history", JSONB(), server_default="[]"))
    op.drop_table("payments")
