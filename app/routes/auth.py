import urllib.parse

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import QuotaOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

_DEFAULT_QUOTA = 10 * 1024 ** 3  # 10 GB
_COOKIE_NAME = "__Secure-neon-auth.session_token"
# Cookie we set on our own domain — HttpOnly so JS cannot read it
_OUR_COOKIE = "ifss_session"


# ── Sign-in proxy ─────────────────────────────────────────────────────────────

class SignInRequest(BaseModel):
    email: EmailStr
    password: str


@router.post("/sign-in")
async def sign_in(body: SignInRequest, request: Request, response: Response):
    """
    Proxy sign-in to Neon Auth.
    Returns the user object and sets an HttpOnly session cookie (ifss_session).
    The frontend does NOT need to handle the token manually.
    """
    base = settings.NEON_AUTH_BASE_URL.rstrip("/")
    origin = str(request.base_url).rstrip("/")

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{base}/sign-in/email",
                json={"email": body.email, "password": body.password},
                headers={"Content-Type": "application/json", "Origin": origin},
                timeout=15.0,
            )
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Auth service unreachable")

    if resp.status_code not in (200, 201):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # Extract full signed token from Neon Auth Set-Cookie header
    full_token: str | None = None
    for header_value in resp.headers.get_list("set-cookie"):
        if _COOKIE_NAME in header_value:
            for part in header_value.split(";"):
                part = part.strip()
                if part.startswith(_COOKIE_NAME + "="):
                    full_token = urllib.parse.unquote(part[len(_COOKIE_NAME) + 1:])
                    break
            if full_token:
                break

    if not full_token:
        raise HTTPException(status_code=502, detail="Auth service did not return a session token")

    # Set the token as an HttpOnly cookie on our domain.
    # JS cannot read HttpOnly cookies → XSS-safe.
    # SameSite=Lax blocks CSRF on state-changing requests.
    secure = not str(request.base_url).startswith("http://localhost")
    response.set_cookie(
        key=_OUR_COOKIE,
        value=full_token,
        httponly=True,
        samesite="lax",
        secure=secure,
        max_age=60 * 60 * 24 * 7,  # 7 days — matches Neon Auth default
        path="/",
    )

    data = resp.json()
    user = data.get("user") or {}
    return {"user": user}


@router.post("/sign-out")
async def sign_out(response: Response):
    """Clear the session cookie."""
    response.delete_cookie(key=_OUR_COOKIE, path="/")
    return {"detail": "Signed out"}


@router.get("/me", response_model=UserOut)
async def me(
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db),
):
    """Return the current user's info with storage quota."""
    used = await db.fetchval(
        "SELECT COALESCE(SUM(size), 0) FROM files WHERE owner_id = $1 AND deleted_at IS NULL",
        current_user["id"],
    )
    quota = await db.fetchval(
        "SELECT quota_bytes FROM user_quotas WHERE owner_id = $1",
        current_user["id"],
    ) or _DEFAULT_QUOTA

    return {
        **current_user,
        "storage_used": used,
        "storage_quota": quota,
        "storage_remaining": max(0, quota - used),
    }


@router.get("/quota", response_model=QuotaOut)
async def quota(
    current_user: dict = Depends(get_current_user),
    db=Depends(get_db),
):
    """Return just the storage quota fields."""
    used = await db.fetchval(
        "SELECT COALESCE(SUM(size), 0) FROM files WHERE owner_id = $1 AND deleted_at IS NULL",
        current_user["id"],
    )
    quota_bytes = await db.fetchval(
        "SELECT quota_bytes FROM user_quotas WHERE owner_id = $1",
        current_user["id"],
    ) or _DEFAULT_QUOTA

    return {
        "storage_used": used,
        "storage_quota": quota_bytes,
        "storage_remaining": max(0, quota_bytes - used),
    }
