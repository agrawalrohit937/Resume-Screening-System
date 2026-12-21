"""Single atomic Redis Token Bucket rate limiter (replaces SlowAPI fixed-window)."""
from __future__ import annotations

import time
from typing import Callable

import structlog
from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse

from core.redis import get_redis
from core.security import decode_token

logger = structlog.get_logger(__name__)

DEFAULT_CAPACITY = 300
DEFAULT_WINDOW_SECONDS = 60
_EXEMPT_PATHS = {"/", "/health", "/favicon.ico", "/docs", "/redoc", "/openapi.json"}

# Atomic Token Bucket script:
# KEYS[1] = bucket key
# ARGV[1] = capacity, ARGV[2] = refill_rate (tokens/sec), ARGV[3] = now, ARGV[4] = cost, ARGV[5] = ttl
_TOKEN_BUCKET_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local refill_rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])
local ttl = tonumber(ARGV[5])

local data = redis.call("HMGET", key, "tokens", "last_refill")
local tokens = tonumber(data[1])
local last_refill = tonumber(data[2])

if tokens == nil or last_refill == nil then
    tokens = capacity
    last_refill = now
else
    local elapsed = math.max(0, now - last_refill)
    tokens = math.min(capacity, tokens + elapsed * refill_rate)
    last_refill = now
end

if tokens >= cost then
    tokens = tokens - cost
    redis.call("HMSET", key, "tokens", tokens, "last_refill", last_refill)
    redis.call("EXPIRE", key, ttl)
    return {1, math.floor(tokens), 0}
end

redis.call("HMSET", key, "tokens", tokens, "last_refill", last_refill)
redis.call("EXPIRE", key, ttl)
local retry_after = math.ceil((cost - tokens) / refill_rate)
return {0, 0, math.max(1, retry_after)}
"""


def get_client_ip(request: Request) -> str:
    if cf_ip := request.headers.get("cf-connecting-ip"):
        return cf_ip.strip()
    if xff := request.headers.get("x-forwarded-for"):
        return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def get_rate_limit_key(request: Request) -> str:
    user = getattr(request.state, "user", None)
    if user and getattr(user, "id", None):
        return f"user:{user.id}"

    auth = request.headers.get("authorization", "")
    token = auth.split(" ", 1)[1].strip() if auth.startswith("Bearer ") else request.cookies.get("access_token")
    if token:
        try:
            payload = decode_token(token)
            if payload and payload.get("sub"):
                return f"user:{payload['sub']}"
        except Exception:
            pass

    return f"ip:{get_client_ip(request)}"


async def check_token_bucket(
    key: str,
    capacity: int,
    window_seconds: int,
    cost: int = 1,
) -> tuple[bool, int, int]:
    """
    Consume `cost` token(s) from the Redis token bucket.
    Returns: (allowed, remaining_tokens, retry_after_seconds)
    """
    refill_rate = capacity / float(max(1, window_seconds))
    ttl = max(1, int(window_seconds) + 1)
    try:
        allowed, remaining, retry_after = await get_redis().eval(
            _TOKEN_BUCKET_LUA,
            1,
            f"tb:{key}",
            capacity,
            refill_rate,
            time.time(),
            cost,
            ttl,
        )
        return bool(int(allowed)), int(remaining), int(retry_after)
    except Exception as exc:
        logger.warning("token_bucket_redis_error_fail_open", key=key, error=str(exc))
        return True, capacity, 0


def rate_limit(
    capacity: int,
    window_seconds: int,
    scope: str = "",
    cost: int = 1,
) -> Callable:
    """FastAPI dependency enforcing an atomic Token Bucket limit per user/IP."""

    async def _dependency(request: Request) -> None:
        bucket_key = f"{scope or request.url.path}:{get_rate_limit_key(request)}"
        allowed, _, retry_after = await check_token_bucket(
            key=bucket_key,
            capacity=capacity,
            window_seconds=window_seconds,
            cost=cost,
        )
        if not allowed:
            logger.warning(
                "rate_limit_exceeded",
                path=request.url.path,
                method=request.method,
                key=bucket_key,
                retry_after=retry_after,
            )
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

    return _dependency


async def global_rate_limit_middleware(request: Request, call_next):
    """Lightweight global default Token Bucket middleware."""
    if request.url.path in _EXEMPT_PATHS or request.method == "OPTIONS":
        return await call_next(request)

    bucket_key = f"global:{get_rate_limit_key(request)}"
    allowed, _, retry_after = await check_token_bucket(
        key=bucket_key,
        capacity=DEFAULT_CAPACITY,
        window_seconds=DEFAULT_WINDOW_SECONDS,
    )
    if not allowed:
        logger.warning(
            "global_rate_limit_exceeded",
            path=request.url.path,
            method=request.method,
            key=bucket_key,
            retry_after=retry_after,
        )
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={"detail": "Too many requests. Please try again later.", "retry_after": str(retry_after)},
            headers={"Retry-After": str(retry_after)},
        )

    return await call_next(request)
