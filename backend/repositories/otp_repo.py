"""Redis-backed OTP repository with automatic TTL expiration."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from core.redis import get_redis
from models import gen_uuid_str
from schemas.otp_schema import OTPModel, OTPPurpose


def _key(prefix: str, email: str, purpose: OTPPurpose) -> str:
    purp = purpose.value if hasattr(purpose, "value") else str(purpose)
    return f"{prefix}:{purp}:{email.lower().strip()}"


def _to_model(raw: str) -> OTPModel:
    data = json.loads(raw)
    data["created_at"] = datetime.fromisoformat(data["created_at"])
    data["expires_at"] = datetime.fromisoformat(data["expires_at"])
    data["_id"] = data["id"]
    return OTPModel(**data)


class OTPRepository:
    def __init__(self, db: Optional[Any] = None, session_factory: Optional[Any] = None):
        pass

    async def create(
        self,
        email: str,
        purpose: OTPPurpose,
        otp_hash: str,
        expire_minutes: int,
        max_attempts: int,
    ) -> OTPModel:
        r = get_redis()
        now = datetime.now(timezone.utc)
        exp = now + timedelta(minutes=expire_minutes)
        ttl = max(1, expire_minutes * 60)
        otp_id = gen_uuid_str()

        payload = {
            "id": otp_id,
            "email": email.lower().strip(),
            "purpose": purpose.value if hasattr(purpose, "value") else str(purpose),
            "otp_hash": otp_hash,
            "attempts": 0,
            "max_attempts": max_attempts,
            "consumed": False,
            "created_at": now.isoformat(),
            "expires_at": exp.isoformat(),
        }
        await r.setex(_key("otp", email, purpose), ttl, json.dumps(payload))

        count_key = _key("otp_count", email, purpose)
        if await r.incr(count_key) == 1:
            await r.expire(count_key, 3600)

        payload.update({"_id": otp_id, "created_at": now, "expires_at": exp})
        return OTPModel(**payload)

    async def get_latest_active(self, email: str, purpose: OTPPurpose) -> Optional[OTPModel]:
        raw = await get_redis().get(_key("otp", email, purpose))
        return _to_model(raw) if raw else None

    async def count_recent(self, email: str, purpose: OTPPurpose, window_minutes: int = 60) -> int:
        val = await get_redis().get(_key("otp_count", email, purpose))
        return int(val) if val else 0

    async def increment_attempts(self, email: str, purpose: OTPPurpose) -> None:
        r = get_redis()
        key = _key("otp", email, purpose)
        raw, ttl = await r.get(key), await r.ttl(key)
        if not raw or ttl <= 0:
            return
        data = json.loads(raw)
        data["attempts"] = data.get("attempts", 0) + 1
        await r.setex(key, ttl, json.dumps(data))

    async def mark_consumed(self, email: str, purpose: OTPPurpose) -> bool:
        return (await get_redis().delete(_key("otp", email, purpose))) > 0

    async def invalidate_active(self, email: str, purpose: OTPPurpose) -> None:
        await get_redis().delete(_key("otp", email, purpose))

    async def delete_all_for(self, email: str, purpose: OTPPurpose) -> None:
        await self.invalidate_active(email, purpose)

    async def atomic_consume_if_valid(
        self, email: str, purpose: OTPPurpose, now: datetime
    ) -> Optional[OTPModel]:
        r = get_redis()
        key = _key("otp", email, purpose)
        raw = await r.get(key)
        if not raw:
            return None
        model = _to_model(raw)
        deleted = await r.delete(key)
        if model.expires_at <= now or deleted == 0:
            return None
        return model
