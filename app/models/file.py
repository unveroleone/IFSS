from pydantic import BaseModel
from datetime import datetime
from typing import Optional

from app.models.share import Visibility


class FileOut(BaseModel):
    id: int
    name: str
    extension: Optional[str]
    owner_id: str  # Neon Auth user UUID
    size: int
    mime_type: Optional[str]
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime]
    file_path: Optional[str]
    checksum: Optional[str]
    is_public: bool
    visibility: Visibility
    tags: Optional[list[str]]
    metadata: Optional[dict]


class FileUpdate(BaseModel):
    is_public: Optional[bool] = None
    tags: Optional[list[str]] = None
    metadata: Optional[dict] = None


class MetadataUpdate(BaseModel):
    tags: Optional[list[str]] = None
    metadata: Optional[dict] = None
    description: Optional[str] = None   # stored inside metadata["description"]


class VisibilityUpdate(BaseModel):
    visibility: Visibility


class FileRename(BaseModel):
    name: str


class ActivityOut(BaseModel):
    id: int
    file_id: int
    share_token: Optional[str]
    event: str
    ip_address: Optional[str]
    user_agent: Optional[str]
    actor_id: Optional[str]
    created_at: datetime
