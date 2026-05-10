from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlmodel import Session

from api.database import get_session
from api.services import wsb_digest

router = APIRouter()


class WsbRunBody(BaseModel):
    subreddit: str = "wallstreetbets"
    sort: str = "hot"
    limit: int = 75
    model: str = "gemma3:4b"
    ollama_host: str = "http://127.0.0.1:11434"
    ollama_mode: str = "auto"
    ollama_timeout: int = 900
    no_fundamentals: bool = False
    fundamentals_max: int = 12
    raw_new: bool = False
    persist: bool = True


@router.post("/wsb/run")
def run_wsb(
    body: WsbRunBody,
    session: Annotated[Session, Depends(get_session)],
):
    """Run one Reddit + Ollama digest (same core logic as `python wsb.py --static --once`)."""
    result = wsb_digest.run_wsb_digest_once(
        subreddit=body.subreddit,
        sort=body.sort,
        limit=body.limit,
        model=body.model,
        ollama_host=body.ollama_host,
        ollama_mode=body.ollama_mode,
        ollama_timeout=body.ollama_timeout,
        no_fundamentals=body.no_fundamentals,
        fundamentals_max=body.fundamentals_max,
        raw_new=body.raw_new,
    )
    digest_text = result.get("digest_markdown") or ""
    if body.persist and digest_text:
        wsb_digest.persist_digest_run(
            session,
            digest_text,
            meta={
                "sort": body.sort,
                "error": result.get("error"),
                "top_tickers": result.get("top_tickers"),
            },
            kind="wsb",
        )
    return result
