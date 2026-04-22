from pydantic import BaseModel
from datetime import datetime
from typing import Optional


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
    tags: Optional[list[str]]
    metadata: Optional[dict]


class FileUpdate(BaseModel):
    is_public: Optional[bool] = None
    tags: Optional[list[str]] = None
    metadata: Optional[dict] = None
