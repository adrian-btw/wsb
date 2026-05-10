from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import Session, select

from api.database import create_db_and_tables, get_session, init_engine
from api.models import DigestRun, Item, Source, WatchlistTicker
from api.routers import digest_wsb, ingest
from api.routers import edgar as edgar_router


# Routers attached after definition to avoid circular imports
def seed_default_sources(session: Session) -> None:
    existing = session.exec(select(Source)).first()
    if existing:
        return
    defaults = [
        Source(
            name="Reddit r/wallstreetbets",
            kind="reddit",
            config_json={"subreddit": "wallstreetbets"},
        ),
        Source(name="RSS feeds", kind="rss", config_json={"feeds": []}),
        Source(name="SEC EDGAR", kind="edgar", config_json={}),
    ]
    for s in defaults:
        session.add(s)
    session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    engine = init_engine()
    with Session(engine) as session:
        seed_default_sources(session)
    yield


app = FastAPI(title="Investment Intel API", lifespan=lifespan)

origins = os.environ.get(
    "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
).split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in origins if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "database": os.environ.get("INTEL_DATABASE_URL", "sqlite:///./data/intel.db"),
    }


@app.get("/items")
def list_items(
    session: Annotated[Session, Depends(get_session)],
    source_kind: str | None = Query(None),
    limit: int = Query(100, le=500),
    offset: int = Query(0, ge=0),
):
    if source_kind:
        src_ids = session.exec(
            select(Source.id).where(Source.kind == source_kind)
        ).all()
        if not src_ids:
            return []
        stmt = (
            select(Item)
            .where(Item.source_id.in_(src_ids))
            .order_by(Item.fetched_at.desc())
            .offset(offset)
            .limit(limit)
        )
    else:
        stmt = select(Item).order_by(Item.fetched_at.desc()).offset(offset).limit(limit)
    rows = session.exec(stmt).all()
    source_ids = {r.source_id for r in rows if r.source_id}
    kinds: dict[int, str] = {}
    if source_ids:
        for s in session.exec(select(Source).where(Source.id.in_(source_ids))).all():
            kinds[s.id] = s.kind
    out: list[dict] = []
    for r in rows:
        d = r.model_dump()
        d["source_kind"] = kinds.get(r.source_id) if r.source_id else None
        out.append(d)
    return out


@app.get("/digest/latest")
def latest_digest(session: Annotated[Session, Depends(get_session)]):
    stmt = select(DigestRun).order_by(DigestRun.created_at.desc()).limit(1)
    row = session.exec(stmt).first()
    if row is None:
        return None
    return {
        "id": row.id,
        "created_at": row.created_at.isoformat(),
        "kind": row.kind,
        "title": row.title,
        "body_markdown": row.body_markdown,
        "meta_json": row.meta_json,
    }


@app.get("/watchlist")
def watchlist(session: Annotated[Session, Depends(get_session)]):
    rows = session.exec(select(WatchlistTicker).order_by(WatchlistTicker.symbol)).all()
    return [{"id": r.id, "symbol": r.symbol, "tags": r.tags} for r in rows]


@app.post("/watchlist")
def watchlist_add(body: dict, session: Annotated[Session, Depends(get_session)]):
    sym = (body.get("symbol") or "").strip().upper()
    if not sym:
        raise HTTPException(400, "symbol required")
    tags = (body.get("tags") or "").strip()
    existing = session.exec(
        select(WatchlistTicker).where(WatchlistTicker.symbol == sym)
    ).first()
    if existing:
        existing.tags = tags
        session.add(existing)
        session.commit()
        session.refresh(existing)
        return {"id": existing.id, "symbol": existing.symbol, "tags": existing.tags}
    row = WatchlistTicker(symbol=sym, tags=tags)
    session.add(row)
    session.commit()
    session.refresh(row)
    return {"id": row.id, "symbol": row.symbol, "tags": row.tags}


@app.delete("/watchlist/{symbol}")
def watchlist_delete(symbol: str, session: Annotated[Session, Depends(get_session)]):
    row = session.exec(
        select(WatchlistTicker).where(WatchlistTicker.symbol == symbol.upper())
    ).first()
    if not row:
        raise HTTPException(404, "not found")
    session.delete(row)
    session.commit()
    return {"deleted": symbol}


app.include_router(digest_wsb.router, prefix="/digest", tags=["digest"])
app.include_router(ingest.router, prefix="/ingest", tags=["ingest"])
app.include_router(edgar_router.router, prefix="/edgar", tags=["edgar"])


@app.post("/refresh")
def refresh_feeds(session: Annotated[Session, Depends(get_session)]):
    """Alias for POST /ingest/refresh — pull RSS feeds into Items."""
    return ingest.run_rss_refresh(session)
