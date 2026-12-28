import time
from collections import defaultdict, deque
from threading import Lock
from typing import Deque, Dict, Tuple
from fastapi import HTTPException, Request, status
from app.core.config import settings

_WINDOW_SECONDS = 60.0
_hits: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)
_lock = Lock()


def reset_rate_limits() -> None:
    """Clear rate-limit buckets (used by tests)."""
    with _lock:
        _hits.clear()


def _resolve_client_ip(request: Request) -> str:
    """Resolve client IP, honoring X-Forwarded-For only when peer is a trusted proxy."""
    peer_ip = request.client.host if request.client else "unknown"
    trusted = set(settings.TRUSTED_PROXIES or [])
    if peer_ip in trusted:
        xff = request.headers.get("x-forwarded-for", "")
        hops = [ip.strip() for ip in xff.split(",") if ip.strip()]
        for ip in reversed(hops):
            if ip not in trusted:
                return ip
        if hops:
            return hops[0]
    return peer_ip


def enforce_auth_rate_limit(request: Request, action: str) -> None:
    """Sliding-window per-IP rate limit for login and registration endpoints."""
    client_ip = _resolve_client_ip(request)
    key = (client_ip, action)
    now = time.monotonic()
    limit = settings.AUTH_RATE_LIMIT_PER_MINUTE

    with _lock:
        bucket = _hits[key]
        cutoff = now - _WINDOW_SECONDS
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(_WINDOW_SECONDS - (now - bucket[0])))
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many authentication attempts. Please wait a minute and try again.",
                headers={"Retry-After": str(retry_after)},
            )
        bucket.append(now)
