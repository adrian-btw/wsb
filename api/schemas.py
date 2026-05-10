from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    source_id: int | None
    title: str
    url: str
    summary: str | None
    published_at: datetime | None
    fetched_at: datetime
    meta_json: dict[str, Any] | None


class DigestRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    kind: str
    title: str | None
    body_markdown: str
    meta_json: dict[str, Any] | None


class WatchlistRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    symbol: str
    tags: str


class WatchlistCreate(BaseModel):
    symbol: str
    tags: str = ""


class HealthRead(BaseModel):
    status: str
    database: str
