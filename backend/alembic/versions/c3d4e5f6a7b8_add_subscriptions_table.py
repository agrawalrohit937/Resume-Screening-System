"""Create subscriptions table, backfill from users, drop subscription columns from users.

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-20
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False, index=True),
        sa.Column("plan", sa.String(length=50), nullable=False, server_default="free", index=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="false", index=True),
        sa.Column("status", sa.String(length=50), nullable=False, server_default="expired"),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=True, index=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")),
    )

    op.execute(
        """
        INSERT INTO subscriptions (id, user_id, plan, is_active, status, start_date, end_date, updated_at)
        SELECT
            gen_random_uuid()::text,
            id,
            COALESCE(plan, 'free'),
            COALESCE(subscription_active, false),
            COALESCE(subscription_status, 'expired'),
            subscription_start_date,
            subscription_end_date,
            COALESCE(plan_updated_at, now())
        FROM users
        ON CONFLICT (user_id) DO NOTHING;
        """
    )

    for col in (
        "plan",
        "subscription_active",
        "subscription_status",
        "subscription_start_date",
        "subscription_end_date",
        "plan_updated_at",
    ):
        op.drop_column("users", col)


def downgrade() -> None:
    op.add_column("users", sa.Column("plan", sa.String(length=50), server_default="free"))
    op.add_column("users", sa.Column("subscription_active", sa.Boolean(), server_default="false"))
    op.add_column("users", sa.Column("subscription_status", sa.String(length=50), server_default="expired"))
    op.add_column("users", sa.Column("subscription_start_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("subscription_end_date", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("plan_updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()")))

    op.execute(
        """
        UPDATE users u
        SET plan = s.plan,
            subscription_active = s.is_active,
            subscription_status = s.status,
            subscription_start_date = s.start_date,
            subscription_end_date = s.end_date,
            plan_updated_at = s.updated_at
        FROM subscriptions s
        WHERE u.id = s.user_id;
        """
    )

    op.drop_table("subscriptions")
