"""
Rate limiting.

Wraps slowapi so route modules get decorators that work whether or not slowapi
is installed and whether or not limiting is enabled. Without this indirection
every route would need its own `if settings.RATE_LIMIT_ENABLED` branch, and a
missing optional dependency would break imports across the app.

Keys are per authenticated user when a token is present, per client IP otherwise,
so one user on a shared NAT can't exhaust everyone else's budget.
"""
import logging
from typing import Callable

from app.core.config import settings

logger = logging.getLogger(__name__)

_AVAILABLE = True
try:
    from slowapi import Limiter
    from slowapi.errors import RateLimitExceeded
    from slowapi.util import get_remote_address
except ImportError:  # pragma: no cover — optional dependency
    _AVAILABLE = False
    Limiter = None  # type: ignore[assignment]
    RateLimitExceeded = None  # type: ignore[assignment]
    logger.warning(
        "slowapi is not installed — rate limiting is disabled. "
        "Install it with: pip install slowapi"
    )


def _identify(request) -> str:
    """
    Rate-limit key: the bearer token's subject if we can read it, else the IP.

    Decoding here duplicates a little work from `get_current_user`, but the
    limiter runs before dependencies resolve and must not raise on bad input.
    """
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        token = auth[7:].strip()
        try:
            from app.core.security import decode_token

            subject = decode_token(token)
            if subject:
                return f"user:{subject}"
        except Exception:
            pass  # fall through to IP

    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return f"ip:{forwarded.split(',')[0].strip()}"
    return f"ip:{get_remote_address(request)}" if _AVAILABLE else "ip:unknown"


enabled = _AVAILABLE and settings.RATE_LIMIT_ENABLED

limiter = (
    Limiter(
        key_func=_identify,
        default_limits=[settings.RATE_LIMIT_DEFAULT],
        storage_uri=settings.REDIS_URL if settings.PIPELINE_BACKEND == "celery" else None,
        # In-memory storage is per-process. That's correct for the single-process
        # thread backend; multi-worker deployments use Redis so counters are shared.
        enabled=enabled,
    )
    if _AVAILABLE
    else None
)


def _decorator(spec: str) -> Callable:
    """Build a route decorator, or a no-op when limiting is unavailable."""
    if not enabled or limiter is None:
        def passthrough(func: Callable) -> Callable:
            return func

        return passthrough
    return limiter.limit(spec)


# Route decorators. The decorated endpoint must accept a `request: Request`
# parameter — slowapi reads the key off it.
limit_auth = _decorator(settings.RATE_LIMIT_AUTH)
limit_create = _decorator(settings.RATE_LIMIT_CREATE)
