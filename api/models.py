from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


def utc_now() -> datetime:
    return datetime.now(UTC)


class Source(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True)
    kind: str = Field(index=True)  # reddit | rss | edgar | manual
    config_json: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Item(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    source_id: int | None = Field(default=None, foreign_key="source.id", index=True)
    external_id: str = Field(default="", index=True)  # dedupe key per source
    title: str = ""
    url: str = ""
    summary: str | None = None
    raw_body: str | None = None
    published_at: datetime | None = None
    fetched_at: datetime = Field(default_factory=utc_now)
    meta_json: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))


class WatchlistTicker(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    symbol: str = Field(unique=True, index=True)
    tags: str = Field(default="")  # comma-separated e.g. gpu,power,cooling
    created_at: datetime = Field(default_factory=utc_now)


class DigestRun(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    created_at: datetime = Field(default_factory=utc_now, index=True)
    kind: str = Field(default="combined", index=True)  # wsb | rss | combined | edgar
    title: str | None = None
    body_markdown: str = ""
    meta_json: dict[str, Any] | None = Field(default=None, sa_column=Column(JSON))
