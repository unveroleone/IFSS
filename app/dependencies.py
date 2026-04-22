import urllib.parse

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

_http_bearer = HTTPBearer()

_COOKIE_NAME = "__Secure-neon-auth.session_token"


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(_http_bearer),
) -> dict:
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    base = settings.NEON_AUTH_BASE_URL.rstrip("/")
    # The client sends the full signed token (decoded cookie value).
    # We forward it as the cookie Neon Auth expects.
    cookie_value = urllib.parse.quote(credentials.credentials, safe=".")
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

    return {
        "id": user["id"],
        "email": user.get("email"),
        "name": user.get("name"),
    }
