from pydantic import BaseModel
from typing import Optional


class UserOut(BaseModel):
    """Shape of the current user decoded from the Neon Auth JWT."""
    id: str
    email: Optional[str]
    name: Optional[str]
    storage_used: Optional[int] = None
    storage_quota: Optional[int] = None
    storage_remaining: Optional[int] = None


class QuotaOut(BaseModel):
    storage_used: int
    storage_quota: int
    storage_remaining: int
