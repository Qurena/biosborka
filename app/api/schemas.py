from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.db.models import ContentKind


class NewsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    text: str
    source: str
    url: str
    published_at: datetime
    fetched_at: datetime
    content_kind: ContentKind
    raw_metadata: dict[str, Any]


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    synthetic_company_id: str
    display_name: str
    role: str
    context: dict[str, Any]
