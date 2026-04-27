from pydantic import BaseModel
from datetime import datetime
from typing import Optional
from enum import Enum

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
    folder_id: Optional[int]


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


class BatchOperation(str, Enum):
    delete = "delete"
    restore = "restore"
    visibility = "visibility"
    add_tags = "add_tags"
    remove_tags = "remove_tags"


class BatchRequest(BaseModel):
    operation: BatchOperation
    file_ids: list[int]
    data: Optional[dict] = None  # e.g. {"visibility": "public"} or {"tags": [...]}


class BatchResult(BaseModel):
    succeeded: list[int]
    failed: list[int]


class TagUpdate(BaseModel):
    add: Optional[list[str]] = None
    remove: Optional[list[str]] = None
    replace: Optional[list[str]] = None  # replaces all tags


class MoveFile(BaseModel):
    folder_id: Optional[int] = None  # None = move to root


class FileVersionOut(BaseModel):
    id: int
    file_id: int
    version: int
    size: int
    checksum: Optional[str]
    created_at: datetime
    created_by: Optional[str]


class FolderOut(BaseModel):
    id: int
    owner_id: str
    name: str
    parent_id: Optional[int]
    created_at: datetime


class FolderCreate(BaseModel):
    name: str
    parent_id: Optional[int] = None

class FolderMoveIn(BaseModel):
    parent_id: Optional[int] = None
