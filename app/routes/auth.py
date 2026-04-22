from fastapi import APIRouter, Depends

from app.dependencies import get_current_user
from app.models.user import UserOut

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=UserOut)
async def me(current_user: dict = Depends(get_current_user)):
    """Return the current user's info decoded from the Neon Auth JWT."""
    return current_user
