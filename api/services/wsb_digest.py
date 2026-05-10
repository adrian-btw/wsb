"""Run one Reddit + Ollama digest cycle (logic mirrored from static CLI path)."""

from __future__ import annotations

import sys

from sqlmodel import Session, select

from api.config import REPO_ROOT

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import wsb as wsb_mod  # noqa: E402
from api.models import DigestRun, Source


def run_wsb_digest_once(
    *,
    subreddit: str = "wallstreetbets",
    sort: str = "hot",
    limit: int = 75,
    model: str = "gemma3:4b",
    ollama_host: str = "http://127.0.0.1:11434",
    ollama_mode: str = "auto",
    ollama_timeout: int = 900,
    no_fundamentals: bool = False,
    fundamentals_max: int = 12,
    raw_new: bool = False,
    state_path: str | None = None,
) -> dict:
    """Fetch Reddit, optional fundamentals, Ollama digest; returns dict for API JSON."""
    state_path = state_path or str(REPO_ROOT / "wsb_state.json")
    fetched_at = wsb_mod.utc_now()
    state = wsb_mod.load_state_migrated(state_path)
    state_key = f"last_seen_{sort}"
    last_seen = set(state.get(state_key) or [])
    stopwords = set(wsb_mod.DEFAULT_TICKER_STOPWORDS)

    raw_posts = wsb_mod.fetch_posts(subreddit, sort, limit)
    posts = raw_posts
    filter_note = None
    subtitle = None
    if sort == "new" and not raw_new:
        posts, filter_note = wsb_mod.filter_posts_for_new_signals(raw_posts)
        subtitle = (
            f"signal-filtered · {filter_note}" if filter_note else "signal-filtered"
        )

    ticker_counts = wsb_mod.build_ticker_counts(posts, stopwords)
    new_posts = [p for p in posts if p.id not in last_seen]
    signal_prompt = sort == "new" and not raw_new
    fund_block = wsb_mod.build_ticker_fundamentals_block(
        ticker_counts,
        max_symbols=fundamentals_max,
        disabled=no_fundamentals,
    )
    prompt = wsb_mod.build_digest_prompt(
        subreddit,
        sort,
        fetched_at,
        top_posts=posts[:15],
        ticker_counts=ticker_counts,
        new_posts=new_posts,
        feed_kind="new_signals" if signal_prompt else "standard",
        filter_banner=filter_note,
        ticker_fundamentals=fund_block.strip() or None,
    )
    digest = ""
    err = None
    try:
        digest = wsb_mod.run_ollama(
            model,
            prompt,
            host=ollama_host,
            mode=ollama_mode,
            timeout_s=ollama_timeout,
            capture_stderr=False,
        )
    except Exception as e:
        err = str(e)

    state[state_key] = list({*list(last_seen)[:5000], *[p.id for p in posts[:200]]})
    state["last_run_utc"] = fetched_at.isoformat()
    wsb_mod.save_state(state_path, state)

    top_tickers = list(ticker_counts.items())[:20]
    return {
        "fetched_at": fetched_at.isoformat(),
        "sort": sort,
        "subtitle": subtitle,
        "error": err,
        "digest_markdown": digest,
        "new_post_count": len(new_posts),
        "post_sample": [
            {"title": p.title, "url": p.reddit_link, "score": p.score}
            for p in posts[:10]
        ],
        "top_tickers": [{"symbol": s, "mentions": c} for s, c in top_tickers],
    }


def persist_digest_run(
    session: Session, body_markdown: str, meta: dict, kind: str = "wsb"
) -> DigestRun:
    row = DigestRun(
        kind=kind, title=f"WSB {kind}", body_markdown=body_markdown, meta_json=meta
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def get_or_create_reddit_source(session: Session) -> Source:
    s = session.exec(select(Source).where(Source.kind == "reddit")).first()
    if s:
        return s
    s = Source(
        name="Reddit r/wallstreetbets",
        kind="reddit",
        config_json={"subreddit": "wallstreetbets"},
    )
    session.add(s)
    session.commit()
    session.refresh(s)
    return s
