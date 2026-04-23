import time
import urllib.parse
from typing import Any

import httpx
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

_http_bearer = HTTPBearer(auto_error=False)  # auto_error=False so cookie auth can still work

# Session cache: token -> (user_dict, expires_at_monotonic)
_session_cache: dict[str, tuple[dict, float]] = {}
_SESSION_TTL = 60.0  # seconds

_COOKIE_NAME = "__Secure-neon-auth.session_token"
_OUR_COOKIE = "ifss_session"


def _cache_get(token: str) -> dict | None:
    entry = _session_cache.get(token)
    if entry and time.monotonic() < entry[1]:
        return entry[0]
    _session_cache.pop(token, None)
    return None


def _cache_set(token: str, user: dict) -> None:
    # Evict stale entries if cache grows large
    if len(_session_cache) > 1000:
        now = time.monotonic()
        expired = [k for k, v in _session_cache.items() if v[1] < now]
        for k in expired:
            del _session_cache[k]
    _session_cache[token] = (user, time.monotonic() + _SESSION_TTL)


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_http_bearer),
) -> dict:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Prefer HttpOnly cookie (browser flow); fall back to Bearer header (API clients)
    token: str | None = request.cookies.get(_OUR_COOKIE)
    if not token and credentials:
        token = credentials.credentials
    if not token:
        raise credentials_exception

    cached = _cache_get(token)
    if cached:
        return cached

    base = settings.NEON_AUTH_BASE_URL.rstrip("/")
    cookie_value = urllib.parse.quote(token, safe=".")
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                f"{base}/get-session",
                headers={"Cookie": f"{_COOKIE_NAME}={cookie_value}"},
                timeout=10.0,
            )
    except httpx.HTTPError:
        raise credentials_exception

    if resp.status_code != 200:
        raise credentials_exception

    data = resp.json()
    user = data.get("user") if data else None
    if not user or not user.get("id"):
        raise credentials_exception

    result = {
        "id": user["id"],
        "email": user.get("email"),
        "name": user.get("name"),
    }
    _cache_set(token, result)
    return result
