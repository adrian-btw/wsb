from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session

from api.database import get_session
from api.services.rss_ingest import (
    feeds_from_env_and_source,
    get_rss_source,
    ingest_feed_urls,
)

router = APIRouter()


def run_rss_refresh(session: Session) -> dict[str, Any]:
    """RSS ingest only (WSB digest remains POST /digest/wsb/run)."""
    src = get_rss_source(session)
    urls = feeds_from_env_and_source(src)
    result = ingest_feed_urls(session, urls, src)
    result["feeds_used"] = urls
    return {"rss": result}


class RssIngestBody(BaseModel):
    urls: list[str] | None = None


@router.post("/rss")
def ingest_rss(
    body: RssIngestBody,
    session: Annotated[Session, Depends(get_session)],
) -> dict[str, Any]:
    """Pull configured RSS feeds (body.urls overrides) and insert new Items."""
    src = get_rss_source(session)
    urls = body.urls if body.urls else feeds_from_env_and_source(src)
    result = ingest_feed_urls(session, urls, src)
    result["feeds_used"] = urls
    return result


@router.post("/refresh")
def refresh_all(session: Annotated[Session, Depends(get_session)]) -> dict[str, Any]:
    return run_rss_refresh(session)
