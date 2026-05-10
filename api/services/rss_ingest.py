"""Fetch RSS/Atom feeds and store normalized Items."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import feedparser
from sqlmodel import Session, select

from api.models import Item, Source, utc_now


def _parse_date(entry: Any) -> datetime | None:
    if getattr(entry, "published_parsed", None):
        try:
            return datetime(*entry.published_parsed[:6], tzinfo=UTC)
        except Exception:
            pass
    if getattr(entry, "published", None):
        try:
            return parsedate_to_datetime(entry.published).replace(tzinfo=UTC)
        except Exception:
            pass
    return None


def _external_id(entry: Any, feed_url: str) -> str:
    uid = getattr(entry, "id", None) or getattr(entry, "link", "") or ""
    raw = f"{feed_url}|{uid}|{getattr(entry, 'title', '')}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def ingest_feed_urls(
    session: Session, feed_urls: list[str], source: Source
) -> dict[str, Any]:
    added = 0
    skipped = 0
    errors: list[str] = []
    for url in feed_urls:
        url = url.strip()
        if not url:
            continue
        try:
            parsed = feedparser.parse(url)
            for entry in parsed.entries:
                ext = _external_id(entry, url)
                exists = session.exec(
                    select(Item).where(
                        Item.source_id == source.id, Item.external_id == ext
                    )
                ).first()
                if exists:
                    skipped += 1
                    continue
                title = getattr(entry, "title", "") or "(no title)"
                link = getattr(entry, "link", "") or url
                summary = getattr(entry, "summary", None) or getattr(
                    entry, "description", None
                )
                if summary and len(summary) > 8000:
                    summary = summary[:8000] + "…"
                pub = _parse_date(entry)
                item = Item(
                    source_id=source.id,
                    external_id=ext,
                    title=title,
                    url=link,
                    summary=summary,
                    published_at=pub,
                    fetched_at=utc_now(),
                    meta_json={"feed_url": url},
                )
                session.add(item)
                added += 1
            session.commit()
        except Exception as e:
            errors.append(f"{url}: {e}")
            session.rollback()
    return {"added": added, "skipped": skipped, "errors": errors}


def get_rss_source(session: Session) -> Source:
    s = session.exec(select(Source).where(Source.kind == "rss")).first()
    if not s:
        s = Source(name="RSS feeds", kind="rss", config_json={"feeds": []})
        session.add(s)
        session.commit()
        session.refresh(s)
    return s


def feeds_from_env_and_source(source: Source) -> list[str]:
    import os

    out: list[str] = []
    env = os.environ.get("INTEL_RSS_FEEDS", "")
    if env:
        out.extend(u.strip() for u in env.split(",") if u.strip())
    cfg = source.config_json or {}
    feeds = cfg.get("feeds") or []
    if isinstance(feeds, list):
        out.extend(str(u).strip() for u in feeds if str(u).strip())
    # Defaults aligned with advice.txt (Substacks/newsletters often expose RSS)
    if not out:
        out = [
            "https://www.notboring.co/feed",
            "https://semianalysis.com/feed/",
        ]
    # Dedupe preserve order
    seen: set[str] = set()
    uniq: list[str] = []
    for u in out:
        if u not in seen:
            seen.add(u)
            uniq.append(u)
    return uniq
