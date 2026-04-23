from pydantic import BaseModel, HttpUrl
from datetime import datetime
from typing import Optional
from enum import Enum


class WebhookEvent(str, Enum):
    file_uploaded = "file.uploaded"
    file_deleted = "file.deleted"
    file_downloaded = "file.downloaded"
    file_shared = "file.shared"


class WebhookCreate(BaseModel):
    url: HttpUrl
    events: list[WebhookEvent]
    template_type: Optional[str] = "generic"


class WebhookOut(BaseModel):
    id: int
    owner_id: str
    url: str
    events: list[str]
    is_active: bool
    created_at: datetime
    template_type: Optional[str] = "generic"


class WebhookUpdate(BaseModel):
    url: Optional[HttpUrl] = None
    events: Optional[list[WebhookEvent]] = None
    is_active: Optional[bool] = None
