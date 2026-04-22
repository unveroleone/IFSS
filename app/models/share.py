from pydantic import BaseModel
from datetime import datetime
from typing import Optional

from enum import Enum


class Visibility(str, Enum):
    private = "private"
    public = "public"
    unlisted = "unlisted"


class ShareLinkCreate(BaseModel):
    password: Optional[str] = None       # plain text, will be hashed
    max_uses: Optional[int] = None       # None = unlimited
    expires_at: Optional[datetime] = None


class ShareLinkOut(BaseModel):
    id: int
    file_id: int
    token: str
    has_password: bool
    max_uses: Optional[int]
    use_count: int
    created_at: datetime
    expires_at: Optional[datetime]


class ShareLinkAccess(BaseModel):
    password: Optional[str] = None       # required if link has a password


class ShareLinkUpdate(BaseModel):
    password: Optional[str] = None       # set new password (empty string = remove)
    remove_password: bool = False
    max_uses: Optional[int] = None
    expires_at: Optional[datetime] = None
    remove_expiry: bool = False
