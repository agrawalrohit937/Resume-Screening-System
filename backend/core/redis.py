"""Shared async Redis client for OTPs, FastAPICache, and Token Bucket rate limiting."""
from __future__ import annotations

from typing import Optional

import certifi
import redis.asyncio as aioredis
import structlog

from core.config import settings

logger = structlog.get_logger(__name__)
_redis_client: Optional[aioredis.Redis] = None


async def connect_redis() -> aioredis.Redis:
    global _redis_client
    if not settings.REDIS_URL:
        raise RuntimeError("REDIS_URL is not configured in environment variables.")
    kwargs = {"encoding": "utf-8", "decode_responses": True}
    if settings.REDIS_URL.startswith("rediss://"):
        kwargs["ssl_ca_certs"] = certifi.where()
    _redis_client = aioredis.from_url(settings.REDIS_URL, **kwargs)
    await _redis_client.ping()
    logger.info("Redis connected successfully")
    return _redis_client


def get_redis() -> aioredis.Redis:
    if _redis_client is None:
        raise RuntimeError("Redis client is not initialized. Call connect_redis() on startup.")
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.close()
        _redis_client = None
        logger.info("Redis connection closed")
