"""Shared SlowAPI rate limiter: proxy-aware IP, user/IP key, JSON 429 handler."""
from __future__ import annotations

import certifi
import structlog
from fastapi import Request
from fastapi.responses import JSONResponse
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

from core.config import settings
from core.security import decode_token

logger = structlog.get_logger(__name__)
DEFAULT_RATE_LIMIT = "300/minute"


def get_client_ip(request: Request) -> str:
    if cf_ip := request.headers.get("cf-connecting-ip"):
        return cf_ip.strip()
    if xff := request.headers.get("x-forwarded-for"):
        return xff.split(",")[0].strip()
    return get_remote_address(request)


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


_storage_uri = settings.REDIS_URL or "memory://"
_storage_options = {"ssl_ca_certs": certifi.where()} if _storage_uri.startswith("rediss://") else {}

limiter = Limiter(
    key_func=get_rate_limit_key,
    default_limits=[DEFAULT_RATE_LIMIT],
    storage_uri=_storage_uri,
    storage_options=_storage_options,
)


async def rate_limit_exceeded_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    headers = dict(exc.headers) if getattr(exc, "headers", None) else {}
    retry_after = str(headers.setdefault("Retry-After", "60"))
    logger.warning(
        "rate_limit_exceeded",
        path=request.url.path,
        method=request.method,
        key=get_rate_limit_key(request),
        detail=str(exc.detail),
    )
    return JSONResponse(
        status_code=429,
        content={"detail": f"Too many requests ({exc.detail}). Try again later.", "retry_after": retry_after},
        headers=headers,
    )
