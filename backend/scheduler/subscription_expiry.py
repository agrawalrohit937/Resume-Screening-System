"""
Subscription Expiry Scheduler Job (Pure PostgreSQL SQLAlchemy 2.0).
Sweeps active paid subscriptions in `subscriptions` table and downgrades expired ones to Free.
"""

from datetime import datetime, timezone, timedelta
from typing import Dict, Any
import structlog
from sqlalchemy import select, update, and_, or_

from config.db import get_pg_session_factory
from models.tables import Subscription, User

logger = structlog.get_logger(__name__)


async def expire_stale_subscriptions(db: Any = None) -> Dict[str, Any]:
    """Sweeps active paid subscriptions and downgrades expired users to Free."""
    now = datetime.now(timezone.utc)
    legacy_cutoff = now - timedelta(days=30)

    try:
        session_factory = get_pg_session_factory()
        async with session_factory() as session:
            stmt = (
                select(Subscription, User.email)
                .join(User, User.id == Subscription.user_id)
                .where(
                    and_(
                        Subscription.is_active == True,
                        Subscription.plan != "free",
                        or_(
                            Subscription.end_date <= now,
                            and_(Subscription.end_date.is_(None), Subscription.updated_at <= legacy_cutoff),
                        ),
                    )
                )
            )
            rows = (await session.execute(stmt)).all()

            if not rows:
                logger.info("subscription_expiry_sweep: no expired subscriptions found")
                return {"expired_count": 0}

            expired_ids = [sub.user_id for sub, _ in rows]
            emails = [email for _, email in rows]

            await session.execute(
                update(Subscription)
                .where(Subscription.user_id.in_(expired_ids))
                .values(
                    plan="free",
                    is_active=False,
                    status="expired",
                    end_date=None,
                    updated_at=now,
                )
            )
            await session.commit()

            logger.info(
                "subscription_expiry_sweep: successfully downgraded expired users",
                count=len(expired_ids),
                emails=emails[:10],
            )
            return {"expired_count": len(expired_ids), "downgraded_ids": expired_ids}

    except Exception as exc:
        logger.exception("subscription_expiry_sweep failed", error=str(exc))
        return {"error": str(exc), "expired_count": 0}


expire_overdue_subscriptions = expire_stale_subscriptions
