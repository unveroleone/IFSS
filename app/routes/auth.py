from fastapi import APIRouter, Depends

from app.database import get_db
from app.dependencies import get_current_user
from app.models.user import QuotaOut, UserOut

router = APIRouter(prefix="/auth", tags=["auth"])

_DEFAULT_QUOTA = 10 * 1024 ** 3  # 10 GB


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
