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


class ShareLinkStatsOut(BaseModel):
    id: int
    file_id: int
    token: str
    use_count: int
    view_count: int
    last_accessed_at: Optional[datetime]
    created_at: datetime
    expires_at: Optional[datetime]
    max_uses: Optional[int]
    has_password: bool
    recent_downloads: list[dict]  # last 10 activity entries


class BulkShareCreate(BaseModel):
    recipients: list[str]            # email or label per link
    password: Optional[str] = None   # same password for all
    max_uses: Optional[int] = None   # per link
    expires_at: Optional[datetime] = None


class ImageLinkCreate(BaseModel):
    expires_at: Optional[datetime] = None


class ImageLinkOut(BaseModel):
    id: int
    file_id: int
    token: str
    expires_at: Optional[datetime]
    created_at: datetime
