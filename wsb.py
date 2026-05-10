from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import random
import re
import subprocess
import sys
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import requests
from rich import box
from rich.align import Align
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.style import Style
from rich.table import Table
from rich.text import Text

USER_AGENT = "stocks-wsb-digest/0.1 (local script)"
DEFAULT_STATE_PATH = "wsb_state.json"

DIGEST_PENDING = """\
(waiting for Ollama…)

If this is the first time you've used this model, the server may be downloading
several GB of weights — watch the terminal where `ollama serve` is running.
You can raise the wait limit with --ollama-timeout (seconds).
"""

LOG = logging.getLogger("wsb")


def setup_logging(verbose: int) -> None:
    level = logging.WARNING
    if verbose >= 1:
        level = logging.INFO
    if verbose >= 2:
        level = logging.DEBUG
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
        force=True,
    )


@dataclass(frozen=True)
class Post:
    id: str
    title: str
    selftext: str
    score: int
    num_comments: int
    created_utc: float
    permalink: str
    url: str
    link_flair_text: str = ""

    @property
    def reddit_link(self) -> str:
        return f"https://www.reddit.com{self.permalink}"


@dataclass
class TabSnapshot:
    """Cached interactive tab: Reddit + tickers + digest (avoid repeat API calls)."""

    wall_time: datetime
    fetched_at: datetime
    posts: list[Post]
    ticker_counts: dict[str, int]
    ticker_examples: dict[str, list[tuple[str, str]]]
    digest: str
    err: str | None
    subtitle: str | None
    sort: str
    new_count: int


def utc_now() -> datetime:
    return datetime.now(UTC)


def format_age(created_utc: float, now: datetime) -> str:
    age_s = max(0, int(now.timestamp() - created_utc))
    if age_s < 60:
        return f"{age_s}s"
    if age_s < 3600:
        return f"{age_s // 60}m"
    if age_s < 86400:
        return f"{age_s // 3600}h"
    return f"{age_s // 86400}d"


def load_state(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        return data
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        return {}


def save_state(path: str, state: dict[str, Any]) -> None:
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, sort_keys=True)
    os.replace(tmp, path)


def load_state_migrated(path: str) -> dict[str, Any]:
    """Includes legacy key ``last_seen_ids`` → ``last_seen_hot``."""
    s = load_state(path)
    if "last_seen_hot" not in s and "last_seen_ids" in s:
        s["last_seen_hot"] = list(s.get("last_seen_ids") or [])
    s.setdefault("last_seen_new", [])
    return s


def fetch_posts(
    subreddit: str,
    sort: str,
    limit: int,
    *,
    timeout_s: int = 20,
    max_attempts: int = 4,
) -> list[Post]:
    LOG.info(
        "reddit: fetching r/%s/%s limit=%s timeout_s=%s max_attempts=%s",
        subreddit,
        sort,
        limit,
        timeout_s,
        max_attempts,
    )
    url = f"https://www.reddit.com/r/{subreddit}/{sort}.json"
    params = {"limit": str(limit)}
    headers = {"User-Agent": USER_AGENT}
    last_err: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            r = requests.get(url, params=params, headers=headers, timeout=timeout_s)

            if r.status_code in (429, 500, 502, 503, 504):
                retry_after = r.headers.get("Retry-After")
                if retry_after and retry_after.isdigit():
                    sleep_s = int(retry_after)
                else:
                    base = min(30.0, 1.5 ** (attempt - 1))
                    sleep_s = base + random.random()
                time.sleep(sleep_s)
                continue

            r.raise_for_status()
            payload = r.json()
            break
        except Exception as e:
            last_err = e
            if attempt == max_attempts:
                raise
            base = min(30.0, 1.5 ** (attempt - 1))
            time.sleep(base + random.random())
    else:
        raise RuntimeError(f"Failed to fetch posts: {last_err}")

    children = payload.get("data", {}).get("children", [])
    posts: list[Post] = []
    for child in children:
        data = child.get("data", {}) if isinstance(child, dict) else {}
        try:
            posts.append(
                Post(
                    id=str(data.get("id") or ""),
                    title=str(data.get("title") or "").strip(),
                    selftext=str(data.get("selftext") or "").strip(),
                    score=int(data.get("score") or 0),
                    num_comments=int(data.get("num_comments") or 0),
                    created_utc=float(data.get("created_utc") or 0.0),
                    permalink=str(data.get("permalink") or ""),
                    url=str(data.get("url") or ""),
                    link_flair_text=str(data.get("link_flair_text") or "").strip(),
                )
            )
        except Exception:
            continue

    out = [p for p in posts if p.id and p.title and p.permalink]
    LOG.info("reddit: parsed %s posts", len(out))
    return out


TICKER_RE = re.compile(r"\$?[A-Z]{2,5}\b")
DEFAULT_TICKER_STOPWORDS = {
    "A",
    "WSB",
    "YOLO",
    "DD",
    "CEO",
    "CFO",
    "SEC",
    "ETF",
    "IMO",
    "IMHO",
    "LOL",
    "LMAO",
    "FOMO",
    "ATH",
    "EPS",
    "USD",
    "FED",
    "GDP",
    "USA",
    "US",
    "IRA",
    "TOS",
    "EOD",
    "AI",
    "AM",
    "PM",
    "OTM",
    "ATM",
    "ITM",
    "DTE",
    "IV",
    "IPO",
    "PE",
    "PS",
    "ROE",
    "YOY",
    "QTD",
    "YTD",
    "TTM",
}


def extract_tickers(text: str, stopwords: set[str]) -> list[str]:
    out: list[str] = []
    for raw in TICKER_RE.findall(text):
        t = raw[1:] if raw.startswith("$") else raw
        if t and t not in stopwords:
            out.append(t)
    return out


def build_ticker_counts(posts: Iterable[Post], stopwords: set[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for p in posts:
        combined = f"{p.title}\n{p.selftext}"
        for t in extract_tickers(combined, stopwords):
            counts[t] = counts.get(t, 0) + 1
    return dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))


def build_ticker_examples(
    posts: Iterable[Post],
    stopwords: set[str],
    *,
    max_examples_per_ticker: int = 2,
) -> dict[str, list[tuple[str, str]]]:
    examples: dict[str, list[tuple[str, str]]] = {}
    for p in posts:
        combined = f"{p.title}\n{p.selftext}"
        tickers = set(extract_tickers(combined, stopwords))
        for t in tickers:
            lst = examples.setdefault(t, [])
            if len(lst) < max_examples_per_ticker:
                lst.append((p.title, p.reddit_link))
    return examples


def truncate_title(title: str, max_chars: int = 20) -> str:
    s = " ".join(title.split())
    if len(s) <= max_chars:
        return s
    return s[: max(0, max_chars - 1)].rstrip() + "…"


# --- Heuristic filter for r/*/new: drop gain/loss brag noise; keep DD / news / discussion ---

_BRAG_TITLE_RES = [
    re.compile(r"\$\s*[\d,.]+(?:\s*[kKmM])?\s*(?:to|→|->)\s*\$", re.I),
    re.compile(r"\b(yolo|gain\s*porn|loss\s*porn)\b", re.I),
    re.compile(r"\bportfolio\b", re.I),
    re.compile(r"\bfinally\s+(?:in\s+the\s+)?green\b", re.I),
    re.compile(r"\b(hit|reached)\s+\$[\d,]+k?\b", re.I),
    re.compile(r"\b\d+(?:\.\d+)?%\s+(?:gain|return|up|down)\b", re.I),
    re.compile(r"\b(thanks|thank\s+you)\s+.{0,40}\b(amd|nvda|mu)\b", re.I),
]
_RECURRING_THREAD_RES = re.compile(
    r"daily\s+discussion|moves\s+tomorrow|weekly\s+earnings\s+thread|"
    r"earnings\s+thread\s+\d|chat\s+thread",
    re.I,
)
_SIGNAL_FLAIR_RES = re.compile(
    r"dd|discussion|news|catalyst|fundamentals|earnings|technical|macro|question|chart",
    re.I,
)
_SIGNAL_CONTENT_RES = re.compile(
    r"\b(dd|due diligence|earnings|sec\b|merger|acquisition|catalyst|breaking|analysis|"
    r"10[- ]?[kq]|guidance|reuters|bloomberg|fda|why\b|how\b|research|macro|fed\b)\b",
    re.I,
)


def is_brag_or_noise_post(p: Post) -> bool:
    t = p.title
    if _RECURRING_THREAD_RES.search(t):
        return True
    for rx in _BRAG_TITLE_RES:
        if rx.search(t):
            return True
    return False


def has_signal_value(p: Post) -> bool:
    """Likely DD, news, or substantive discussion (not exhaustive)."""
    if is_brag_or_noise_post(p):
        return False
    flair = p.link_flair_text or ""
    if _SIGNAL_FLAIR_RES.search(flair):
        return True
    if len(p.selftext) >= 400:
        return True
    blob = f"{p.title}\n{p.selftext[:1600]}"
    if _SIGNAL_CONTENT_RES.search(blob):
        return True
    return False


def filter_posts_for_new_signals(posts: list[Post]) -> tuple[list[Post], str]:
    strict = [p for p in posts if has_signal_value(p)]
    if len(strict) >= 6:
        return strict, "strict · flair / keywords / long writeups"
    relaxed = [p for p in posts if not is_brag_or_noise_post(p)]
    if relaxed:
        return relaxed[:60], "relaxed · dropped brag + recurring threads only"
    return posts[
        :35
    ], "fallback · filters removed almost everything — showing raw slice"


def summarize_posts_for_prompt(
    posts: list[Post], now: datetime, max_posts: int = 15
) -> str:
    lines: list[str] = []
    for p in posts[:max_posts]:
        excerpt = p.selftext.replace("\n", " ").strip()
        if len(excerpt) > 240:
            excerpt = excerpt[:240].rstrip() + "…"
        lines.append(
            f"- {p.title}\n"
            f"  score={p.score} comments={p.num_comments} age={format_age(p.created_utc, now)}\n"
            f"  link={p.reddit_link}\n"
            f"  excerpt={excerpt if excerpt else '(no selftext)'}"
        )
    return "\n".join(lines)


def summarize_tickers_for_prompt(
    ticker_counts: dict[str, int], max_items: int = 25
) -> str:
    items = list(ticker_counts.items())[:max_items]
    if not items:
        return "(none)"
    return "\n".join([f"- {t}: {c}" for t, c in items])


def _fmt_mcap(n: float | int | None) -> str:
    if n is None:
        return "?"
    try:
        x = float(n)
    except (TypeError, ValueError):
        return "?"
    if x >= 1e12:
        return f"~${x / 1e12:.2f}T"
    if x >= 1e9:
        return f"~${x / 1e9:.2f}B"
    if x >= 1e6:
        return f"~${x / 1e6:.2f}M"
    return f"~${x:,.0f}"


def build_ticker_fundamentals_block(
    ticker_counts: dict[str, int],
    *,
    max_symbols: int = 12,
    disabled: bool = False,
) -> str:
    """
    Short Yahoo-backed snapshot for top-mentioned symbols (optional; rate-limit friendly).
    """
    if disabled or not ticker_counts:
        return ""
    try:
        import yfinance as yf
    except ImportError:
        return (
            "TickerFundamentals: not installed. Run `pip install yfinance` for market-cap / "
            "price / 52w context.\n"
        )
    lines: list[str] = []
    for sym, mentions in list(ticker_counts.items())[:max_symbols]:
        sym_clean = sym.strip().upper()
        if not sym_clean.isalpha() or not (2 <= len(sym_clean) <= 5):
            continue
        try:
            t = yf.Ticker(sym_clean)
            info = t.info or {}
            mc = info.get("marketCap")
            last = (
                info.get("currentPrice")
                or info.get("regularMarketPreviousClose")
                or info.get("previousClose")
            )
            yh = info.get("fiftyTwoWeekHigh")
            yl = info.get("fiftyTwoWeekLow")
            extra = ""
            if last is not None and yh not in (None, 0) and yl not in (None, 0):
                try:
                    span = float(yh) - float(yl)
                    pos = (float(last) - float(yl)) / span if span else 0.0
                    extra = f", 52w-pos≈{pos:.0%} of range"
                except (TypeError, ValueError, ZeroDivisionError):
                    pass
            lines.append(
                f"- **{sym_clean}** (mentions≈{mentions}): mcap {_fmt_mcap(mc)}, "
                f"last≈{last if last is not None else '?'}, "
                f"52w [{yl if yl is not None else '?'} – {yh if yh is not None else '?'}]{extra}"
            )
        except Exception as e:
            LOG.debug("yfinance %s: %s", sym_clean, e)
            lines.append(
                f"- **{sym_clean}** (mentions≈{mentions}): (quote unavailable)"
            )
    if not lines:
        return "TickerFundamentals: no liquid symbols matched top tickers.\n"
    return "\n".join(lines) + "\n"


def run_ollama_http(
    host: str,
    model: str,
    prompt: str,
    *,
    timeout_s: int,
) -> str:
    """
    Call Ollama's HTTP API (same path the CLI uses). Avoids subprocess stdin/stderr deadlocks
    while the server downloads weights or runs inference.
    """
    url = f"{host.rstrip('/')}/api/generate"
    # connect timeout + read timeout; read must cover model pull + generation (can be many minutes).
    req_timeout: tuple[float, float] | None
    if timeout_s <= 0:
        req_timeout = None
    else:
        req_timeout = (min(30.0, float(timeout_s)), float(timeout_s))
    LOG.info(
        "ollama: POST %s model=%s prompt_chars=%d timeout=%s",
        url,
        model,
        len(prompt),
        req_timeout,
    )
    t0 = time.monotonic()
    r = requests.post(
        url,
        json={"model": model, "prompt": prompt, "stream": False},
        timeout=req_timeout,
    )
    elapsed = time.monotonic() - t0
    try:
        body = r.json()
    except ValueError:
        body = {}
    if r.status_code >= 400:
        msg = body.get("error") if isinstance(body, dict) else None
        detail = msg or (r.text[:2000] if r.text else r.reason)
        LOG.warning(
            "ollama: HTTP %s after %.2fs: %s", r.status_code, elapsed, detail[:500]
        )
        raise RuntimeError(f"ollama HTTP {r.status_code}: {detail}")
    if not isinstance(body, dict):
        raise RuntimeError("ollama: unexpected JSON from /api/generate")
    text = (body.get("response") or "").strip()
    LOG.info(
        "ollama: HTTP ok in %.2fs response_chars=%d done=%s",
        elapsed,
        len(text),
        body.get("done"),
    )
    return text


def run_ollama_cli(
    model: str,
    prompt: str,
    *,
    timeout_s: int = 120,
    capture_stderr: bool = False,
) -> str:
    """
    Run `ollama run <model>` with the prompt on stdin (fallback when HTTP is unavailable).

    Important: `ollama run` often writes lots of progress/spinner output to stderr (especially
    during pulls). Using subprocess.run(capture_output=True) can deadlock when stderr fills the
    OS pipe buffer before the process exits. We avoid that by either discarding stderr (default)
    or draining stderr in a background thread when capture_stderr=True.
    """
    cmd = ["ollama", "run", model]
    stderr_dest: int | subprocess.PIPE | None = subprocess.DEVNULL
    if capture_stderr:
        stderr_dest = subprocess.PIPE

    LOG.info(
        "ollama: spawning cmd=%s prompt_chars=%d timeout_s=%d capture_stderr=%s",
        cmd,
        len(prompt),
        timeout_s,
        capture_stderr,
    )
    t0 = time.monotonic()

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=stderr_dest,
        text=True,
    )

    stderr_chunks: list[str] = []

    def drain_stderr() -> None:
        if proc.stderr is None:
            return
        try:
            while True:
                chunk = proc.stderr.read(8192)
                if not chunk:
                    break
                stderr_chunks.append(chunk)
                if LOG.isEnabledFor(logging.DEBUG):
                    LOG.debug("ollama stderr chunk (%d bytes)", len(chunk))
        except Exception as e:
            LOG.debug("ollama stderr drain stopped: %s", e)

    drain_thread: threading.Thread | None = None
    if capture_stderr:
        drain_thread = threading.Thread(target=drain_stderr, daemon=True)
        drain_thread.start()

    stdout = ""

    def read_stdout_safe() -> str:
        assert proc.stdout is not None
        return proc.stdout.read() or ""

    try:
        if capture_stderr:
            # communicate() reads stderr too — cannot use it while stderr is drained in another thread.
            try:
                proc.stdin.write(prompt)
                proc.stdin.close()
            except BrokenPipeError as e:
                LOG.warning("ollama: broken pipe writing stdin: %s", e)

            out_holder: list[str] = []
            err_holder: list[Exception] = []

            def read_stdout_thread() -> None:
                try:
                    LOG.info(
                        "ollama: reading stdout (stderr is being drained on the side)..."
                    )
                    out_holder.append(read_stdout_safe())
                except Exception as e:
                    err_holder.append(e)

            tout = threading.Thread(target=read_stdout_thread, daemon=True)
            tout.start()
            tout.join(timeout=None if timeout_s <= 0 else timeout_s)
            if tout.is_alive():
                LOG.error(
                    "ollama: stdout read timed out after %.1fs (killing pid=%s)",
                    time.monotonic() - t0,
                    proc.pid,
                )
                proc.kill()
                tout.join(timeout=5)
                stderr_tail = "".join(stderr_chunks)[-4000:]
                msg = f"timed out after {timeout_s}s"
                if stderr_tail.strip():
                    msg = f"{msg}\n--- stderr tail ---\n{stderr_tail}"
                raise RuntimeError(msg)
            if err_holder:
                raise RuntimeError(
                    f"ollama stdout read failed: {err_holder[0]}"
                ) from err_holder[0]
            stdout = out_holder[0] if out_holder else ""
            proc.wait(timeout=60)
        else:
            # stderr → DEVNULL: safe to use communicate(); avoids stderr pipe deadlock from pull spinners.
            LOG.info(
                "ollama: waiting for response (stderr discarded; use --ollama-capture-stderr to log it)..."
            )
            stdout, _ = proc.communicate(
                input=prompt, timeout=None if timeout_s <= 0 else timeout_s
            )
    except subprocess.TimeoutExpired:
        LOG.error(
            "ollama: communicate timeout after %.1fs (killing pid=%s)",
            time.monotonic() - t0,
            proc.pid,
        )
        proc.kill()
        try:
            proc.communicate(timeout=10)
        except Exception:
            pass
        stderr_tail = "".join(stderr_chunks)[-4000:]
        msg = f"timed out after {timeout_s}s"
        if stderr_tail.strip():
            msg = f"{msg}\n--- stderr tail ---\n{stderr_tail}"
        raise RuntimeError(msg) from None
    finally:
        if drain_thread is not None:
            drain_thread.join(timeout=5)

    elapsed = time.monotonic() - t0
    stderr_text = "".join(stderr_chunks)
    LOG.info(
        "ollama: finished in %.2fs returncode=%s stdout_chars=%d stderr_chars=%d",
        elapsed,
        proc.returncode,
        len(stdout or ""),
        len(stderr_text),
    )
    if proc.returncode != 0:
        tail = stderr_text.strip()[-4000:] if stderr_text.strip() else ""
        err = tail or f"ollama exited with code {proc.returncode}"
        LOG.warning("ollama: failure stderr_tail=%r", tail[:500])
        raise RuntimeError(err)

    return (stdout or "").strip()


def run_ollama(
    model: str,
    prompt: str,
    *,
    host: str,
    mode: str,
    timeout_s: int,
    capture_stderr: bool,
) -> str:
    """
    mode: auto | http | cli
    - http: talk to Ollama server only (recommended when `ollama serve` is running).
    - cli: subprocess only (legacy).
    - auto: try HTTP first, fall back to CLI if connection fails.
    """
    if mode == "cli":
        return run_ollama_cli(
            model, prompt, timeout_s=timeout_s, capture_stderr=capture_stderr
        )
    if mode == "http":
        return run_ollama_http(host, model, prompt, timeout_s=timeout_s)

    # auto
    try:
        return run_ollama_http(host, model, prompt, timeout_s=timeout_s)
    except requests.exceptions.ConnectionError as e:
        LOG.warning("ollama: HTTP unavailable (%s); falling back to CLI", e)
        return run_ollama_cli(
            model, prompt, timeout_s=timeout_s, capture_stderr=capture_stderr
        )


def build_digest_prompt(
    subreddit: str,
    sort: str,
    now: datetime,
    top_posts: list[Post],
    ticker_counts: dict[str, int],
    new_posts: list[Post],
    *,
    feed_kind: str = "hot",
    filter_banner: str | None = None,
    ticker_fundamentals: str | None = None,
) -> str:
    context = ""
    if feed_kind == "new_signals":
        context = (
            "Context: posts come from /new after automated filtering that REMOVES typical "
            "gain/loss brag posts and recurring megathreads when possible. "
            "Prioritize due diligence, news, catalysts, and substantive discussion.\n"
            f"Filter_mode: {filter_banner or 'unknown'}\n\n"
        )
    fund_block = ""
    if ticker_fundamentals:
        fund_block = (
            "TickerFundamentals (external reference; verify before trading; stale vs posts):\n"
            f"{ticker_fundamentals}\n\n"
        )
    ticker_lens_hint = (
        "In ## TickerLens, cross-reference mention density with TickerFundamentals when present: "
        "classify each notable name as mega/large/mid/small/micro by market cap, note if price is "
        "extended vs 52-week range, separate meme/chase chatter from catalyst-driven discussion, "
        "and name one concrete risk (liquidity, dilution, earnings gap, concentration). "
        "If fundamentals are missing for a symbol, say so and rely only on post tone.\n\n"
    )
    return (
        "You are a market-sentiment analyst reading r/"
        f"{subreddit} ({sort}). Produce a concise, structured digest for a human.\n\n"
        f"{context}"
        f"{ticker_lens_hint}"
        "Output MUST use these headings exactly (markdown style):\n"
        "## Themes\n"
        "## Movers\n"
        "## TickerLens\n"
        "## BullCase\n"
        "## BearCase\n"
        "## Catalysts\n"
        "## Risks\n"
        "## MemeMeter\n"
        "## WhatChanged\n\n"
        f"Timestamp_UTC: {now.isoformat()}\n\n"
        f"{fund_block}"
        "TopPosts:\n"
        f"{summarize_posts_for_prompt(top_posts, now)}\n\n"
        "TickerMentions:\n"
        f"{summarize_tickers_for_prompt(ticker_counts)}\n\n"
        "NewSinceLastRun:\n"
        f"{summarize_posts_for_prompt(new_posts, now, max_posts=10) if new_posts else '(none)'}\n"
    )


def build_top_posts_table(
    posts: list[Post], now: datetime, max_rows: int = 15
) -> Table:
    t = Table(box=box.SIMPLE, expand=True)
    t.add_column("Age", no_wrap=True, style="cyan")
    t.add_column("Score", no_wrap=True, justify="right")
    t.add_column("Cmt", no_wrap=True, justify="right")
    t.add_column("Title", overflow="fold")
    t.add_column("Link", overflow="fold")
    for p in posts[:max_rows]:
        t.add_row(
            format_age(p.created_utc, now),
            str(p.score),
            str(p.num_comments),
            p.title,
            p.reddit_link,
        )
    return t


def build_ticker_table(
    ticker_counts: dict[str, int],
    ticker_examples: dict[str, list[tuple[str, str]]],
    *,
    max_rows: int = 20,
) -> Table:
    t = Table(box=box.SIMPLE, expand=True)
    t.add_column("Ticker", no_wrap=True, style="magenta")
    t.add_column("Mentions", no_wrap=True, justify="right")
    t.add_column("Examples", overflow="fold")
    for sym, cnt in list(ticker_counts.items())[:max_rows]:
        ex = ticker_examples.get(sym) or []
        if not ex:
            t.add_row(sym, str(cnt), "")
            continue

        cell = Text()
        for title, url in ex[:2]:
            label = truncate_title(title, 20)
            cell.append(label, style=Style(link=url, underline=True, color="cyan"))
            cell.append("\n")
        if cell.plain.endswith("\n"):
            cell = cell[:-1]
        t.add_row(sym, str(cnt), cell)
    return t


def digest_to_renderable(digest: str, *, as_pending: bool = False) -> RenderableType:
    """Render digest as Markdown when possible; fallback to colored plain text."""
    if as_pending:
        return Text(digest, style="dim")
    s = digest.strip()
    if not s:
        return Text("(no digest)", style="dim italic")
    try:
        return Markdown(s, code_theme="monokai")
    except Exception:
        return digest_fallback_plain(s)


def digest_fallback_plain(s: str) -> RenderableType:
    """Colored fallback when Markdown fails (headers highlighted)."""
    out: list[Text] = []
    for line in s.splitlines():
        stripped = line.strip()
        if stripped.startswith("### "):
            out.append(Text(line + "\n", style="bold yellow"))
        elif stripped.startswith("## "):
            out.append(Text(line + "\n", style="bold cyan"))
        elif stripped.startswith("# "):
            out.append(Text(line + "\n", style="bold magenta"))
        else:
            out.append(Text(line + "\n"))
    return Group(*out) if out else Text(s)


def build_dashboard_renderable(
    *,
    subreddit: str,
    sort: str,
    limit: int,
    model: str,
    fetched_at: datetime,
    posts: list[Post],
    ticker_counts: dict[str, int],
    ticker_examples: dict[str, list[str]],
    digest: str,
    new_count: int,
    error: str | None,
    subtitle: str | None = None,
    digest_as_pending: bool = False,
) -> RenderableType:
    header = Text()
    header.append("WSB Scrape + Ollama Terminal Digest", style="bold")
    header.append(f"   r/{subreddit}/{sort}", style="dim")
    if subtitle:
        header.append(f"   {subtitle}", style="cyan")
    header.append(
        f"   fetched={fetched_at.strftime('%Y-%m-%d %H:%M:%S')} UTC", style="dim"
    )
    header.append(f"   limit={limit}", style="dim")
    header.append(f"   model={model}", style="dim")
    header.append(f"   new={new_count}", style="dim")

    if error:
        header.append(f"   error={error}", style="bold red")

    top_posts = Panel(
        build_top_posts_table(posts, fetched_at), title="Top posts", border_style="blue"
    )
    tickers = Panel(
        build_ticker_table(ticker_counts, ticker_examples),
        title="Ticker mentions",
        border_style="magenta",
    )
    digest_panel = Panel(
        Align.left(digest_to_renderable(digest, as_pending=digest_as_pending)),
        title="Ollama digest",
        border_style="green",
    )

    return Group(
        Panel(header, box=box.SQUARE),
        Group(top_posts, tickers, digest_panel),
    )


def render_dashboard(
    console: Console,
    *,
    subreddit: str,
    sort: str,
    limit: int,
    model: str,
    fetched_at: datetime,
    posts: list[Post],
    ticker_counts: dict[str, int],
    ticker_examples: dict[str, list[str]],
    digest: str,
    new_count: int,
    error: str | None,
    subtitle: str | None = None,
    digest_as_pending: bool = False,
) -> None:
    console.clear()
    console.print(
        build_dashboard_renderable(
            subreddit=subreddit,
            sort=sort,
            limit=limit,
            model=model,
            fetched_at=fetched_at,
            posts=posts,
            ticker_counts=ticker_counts,
            ticker_examples=ticker_examples,
            digest=digest,
            new_count=new_count,
            error=error,
            subtitle=subtitle,
            digest_as_pending=digest_as_pending,
        )
    )


def parse_args(argv: list[str]) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Scrape r/wallstreetbets and generate an Ollama digest."
    )
    p.add_argument("--subreddit", default="wallstreetbets")
    p.add_argument("--sort", default="hot", choices=["hot", "new", "top", "rising"])
    p.add_argument("--limit", type=int, default=75)
    p.add_argument(
        "--interval-seconds",
        type=int,
        default=900,
        help="Seconds between fetch+digest cycles when looping (default: 900 = 15 minutes).",
    )
    p.add_argument("--once", action="store_true")
    p.add_argument(
        "--model", default="gemma3:4b", help="Ollama model tag (default: gemma3:4b)."
    )
    p.add_argument("--state-path", default=DEFAULT_STATE_PATH)
    p.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="More logging to stderr (-v INFO, -vv DEBUG). Does not affect the Rich dashboard.",
    )
    p.add_argument(
        "--ollama-host",
        default="http://127.0.0.1:11434",
        metavar="URL",
        help="Ollama HTTP base URL (default: http://127.0.0.1:11434). Used when mode is http or auto.",
    )
    p.add_argument(
        "--ollama-mode",
        choices=["auto", "http", "cli"],
        default="auto",
        help=(
            "How to run the digest: http = POST /api/generate (best when `ollama serve` is running); "
            "cli = `ollama run` subprocess; auto = try http, then CLI if connection refused."
        ),
    )
    p.add_argument(
        "--ollama-timeout",
        type=int,
        default=900,
        metavar="SEC",
        help="Max seconds to wait for Ollama (default: 900). First-time model pulls may need longer.",
    )
    p.add_argument(
        "--ollama-capture-stderr",
        action="store_true",
        help=(
            "CLI only: capture Ollama stderr (pull progress, spinners). "
            "Uses a drain thread so pipes do not deadlock."
        ),
    )
    p.add_argument(
        "--raw-new",
        action="store_true",
        help="With --sort new, include all posts (disable signal / brag filtering).",
    )
    p.add_argument(
        "--static",
        action="store_true",
        help=(
            "Use scrolling terminal mode (Rich Live loop) instead of the default interactive Textual UI "
            "(keys 1=Popular, 2=New filtered, r=refresh, q=quit). Implied when using --once."
        ),
    )
    p.add_argument(
        "--tab-cache-ttl",
        type=int,
        default=900,
        metavar="SEC",
        help=(
            "Interactive UI only: reuse last Reddit+Ollama result per tab for this many seconds "
            "(default 900). Press r to force refresh. Reduces Reddit rate-limit risk."
        ),
    )
    p.add_argument(
        "--no-fundamentals",
        action="store_true",
        help="Do not call yfinance for market-cap / 52w context in the digest prompt.",
    )
    p.add_argument(
        "--fundamentals-max",
        type=int,
        default=12,
        metavar="N",
        help="Max tickers to enrich with yfinance (default 12).",
    )
    p.add_argument(
        "--no-mouse",
        action="store_true",
        help="Interactive UI only: disable mouse reporting (easier text selection / copy; wheel scroll disabled).",
    )
    return p.parse_args(argv)


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    setup_logging(args.verbose)
    # One-shot runs are always the static/Live path; default is the Textual TUI.
    use_static = args.static or args.once
    if not use_static:
        return run_interactive_ui(args)

    console = Console()
    stopwords = set(DEFAULT_TICKER_STOPWORDS)

    while True:
        LOG.info("cycle: start")
        fetched_at = utc_now()
        state = load_state_migrated(args.state_path)
        state_key = f"last_seen_{args.sort}"
        last_seen = set(state.get(state_key) or [])

        posts: list[Post] = []
        ticker_counts: dict[str, int] = {}
        ticker_examples: dict[str, list[str]] = {}
        digest = ""
        err: str | None = None
        new_posts: list[Post] = []
        dashboard_already_shown = False
        subtitle: str | None = None

        try:
            raw_posts = fetch_posts(args.subreddit, args.sort, args.limit)
            posts = raw_posts
            filter_note: str | None = None
            if args.sort == "new" and not args.raw_new:
                posts, filter_note = filter_posts_for_new_signals(raw_posts)
                subtitle = (
                    f"signal-filtered · {filter_note}"
                    if filter_note
                    else "signal-filtered"
                )

            ticker_counts = build_ticker_counts(posts, stopwords)
            ticker_examples = build_ticker_examples(posts, stopwords)
            new_posts = [p for p in posts if p.id not in last_seen]
            LOG.info(
                "stats: tickers=%s new_posts=%s",
                len(ticker_counts),
                len(new_posts),
            )

            signal_prompt = args.sort == "new" and not args.raw_new
            fund_block = build_ticker_fundamentals_block(
                ticker_counts,
                max_symbols=args.fundamentals_max,
                disabled=args.no_fundamentals,
            )
            prompt = build_digest_prompt(
                args.subreddit,
                args.sort,
                fetched_at,
                top_posts=posts[:15],
                ticker_counts=ticker_counts,
                new_posts=new_posts,
                feed_kind="new_signals" if signal_prompt else "standard",
                filter_banner=filter_note,
                ticker_fundamentals=fund_block.strip() or None,
            )
            LOG.info("cycle: showing dashboard (digest updates in place via Live)")
            console.clear()
            pending = build_dashboard_renderable(
                subreddit=args.subreddit,
                sort=args.sort,
                limit=args.limit,
                model=args.model,
                fetched_at=fetched_at,
                posts=posts,
                ticker_counts=ticker_counts,
                ticker_examples=ticker_examples,
                digest=DIGEST_PENDING,
                new_count=len(new_posts),
                error=None,
                subtitle=subtitle,
                digest_as_pending=True,
            )
            print(
                "Ollama digest in progress (first run may download model weights). "
                "See `ollama serve` terminal for progress; use -v for timestamps on stderr.",
                file=sys.stderr,
            )
            with Live(
                pending, console=console, refresh_per_second=4, transient=False
            ) as live:
                live.update(pending)
                try:
                    digest = run_ollama(
                        args.model,
                        prompt,
                        host=args.ollama_host,
                        mode=args.ollama_mode,
                        timeout_s=args.ollama_timeout,
                        capture_stderr=args.ollama_capture_stderr,
                    )
                except Exception as e:
                    digest = ""
                    err = f"ollama: {e}"
                    LOG.error(
                        "ollama: digest failed: %s",
                        e,
                        exc_info=LOG.isEnabledFor(logging.DEBUG),
                    )
                final_view = build_dashboard_renderable(
                    subreddit=args.subreddit,
                    sort=args.sort,
                    limit=args.limit,
                    model=args.model,
                    fetched_at=fetched_at,
                    posts=posts,
                    ticker_counts=ticker_counts,
                    ticker_examples=ticker_examples,
                    digest=digest,
                    new_count=len(new_posts),
                    error=err,
                    subtitle=subtitle,
                    digest_as_pending=False,
                )
                live.update(final_view)
            dashboard_already_shown = True

            state[state_key] = list(
                {*list(last_seen)[:5000], *[p.id for p in posts[:200]]}
            )
            state["last_run_utc"] = fetched_at.isoformat()
            save_state(args.state_path, state)
        except Exception as e:
            err = str(e)
            LOG.error("cycle: failed: %s", e, exc_info=LOG.isEnabledFor(logging.DEBUG))

        if not dashboard_already_shown:
            LOG.info("cycle: dashboard render (error path or empty cycle)")
            render_dashboard(
                console,
                subreddit=args.subreddit,
                sort=args.sort,
                limit=args.limit,
                model=args.model,
                fetched_at=fetched_at,
                posts=posts,
                ticker_counts=ticker_counts,
                ticker_examples=ticker_examples,
                digest=digest,
                new_count=len(new_posts),
                error=err,
                subtitle=subtitle,
                digest_as_pending=False,
            )

        if args.once:
            LOG.info("cycle: --once exiting")
            return 0

        sleep_s = max(5, int(args.interval_seconds))
        LOG.info("cycle: sleeping %ss until next fetch", sleep_s)
        time.sleep(sleep_s)


def run_interactive_ui(args: argparse.Namespace) -> int:
    """Keyboard-driven UI: Popular (hot) vs New (signal-filtered)."""
    try:
        from textual.app import App, ComposeResult
        from textual.binding import Binding
        from textual.containers import ScrollableContainer
        from textual.widgets import Footer, Header, Static
    except ImportError as e:
        print("Install textual: pip install textual", file=sys.stderr)
        raise SystemExit(1) from e

    stopwords = set(DEFAULT_TICKER_STOPWORDS)

    class WsbInteractive(App[None]):
        BINDINGS = [
            Binding("1", "hot", "Popular"),
            Binding("2", "new_tab", "New"),
            Binding("r", "refresh", "Refresh"),
            Binding("m", "toggle_mouse", "Mouse"),
            Binding("q", "quit", "Quit"),
        ]

        def __init__(self, cli_args: argparse.Namespace) -> None:
            super().__init__()
            self.cli_args = cli_args
            self._busy = False
            self._last_tab = "hot"
            self._tab_cache: dict[str, TabSnapshot] = {}
            self._mouse_reporting_enabled = True

        def compose(self) -> ComposeResult:
            yield Header(show_clock=True)
            yield ScrollableContainer(Static("Starting…", id="main"))
            yield Footer()

        async def on_mount(self) -> None:
            if self.cli_args.no_mouse:
                self._set_mouse_reporting(False)
            self._set_nav("hot")
            body = self.query_one("#main", Static)
            body.update("Loading Reddit + Ollama…")
            # Don't await long-running work in on_mount; let the first paint happen.
            self.run_worker(self._load_tab("hot"), exclusive=True)

        async def action_hot(self) -> None:
            await self._load_tab("hot")

        async def action_new_tab(self) -> None:
            await self._load_tab("new")

        async def action_refresh(self) -> None:
            await self._load_tab(self._last_tab, force=True)

        async def action_toggle_mouse(self) -> None:
            self._set_mouse_reporting(not self._mouse_reporting_enabled)
            self._set_nav(self._last_tab)

        def _set_mouse_reporting(self, enabled: bool) -> None:
            driver = getattr(self, "_driver", None)
            if driver is None:
                self._mouse_reporting_enabled = enabled
                return
            if enabled:
                fn = getattr(driver, "_enable_mouse_support", None)
            else:
                fn = getattr(driver, "_disable_mouse_support", None)
            if callable(fn):
                try:
                    fn()
                except Exception:
                    pass
            self._mouse_reporting_enabled = enabled

        def _set_nav(self, which: str) -> None:
            mouse = "mouse:scroll" if self._mouse_reporting_enabled else "mouse:select"
            # Textual Header doesn't render Rich markup; use plain text + an active marker.
            hot = "▶ 1 Popular" if which == "hot" else "  1 Popular"
            new = "▶ 2 New" if which == "new" else "  2 New"
            self.sub_title = f"{hot} · {new} · r refresh · m {mouse} · q quit"

        async def _load_tab(self, which: str, *, force: bool = False) -> None:
            if self._busy:
                return
            self._busy = True
            self._last_tab = which
            self._set_nav(which)
            body = self.query_one("#main", Static)
            body.update(Text("Loading Reddit + Ollama…", style="bold yellow"))
            try:
                ttl = max(60, int(self.cli_args.tab_cache_ttl))

                def run_fetch() -> RenderableType:
                    now = utc_now()
                    if not force:
                        snap = self._tab_cache.get(which)
                        if snap is not None:
                            age_s = (now - snap.wall_time).total_seconds()
                            if age_s < ttl:
                                LOG.info(
                                    "interactive: cache hit tab=%s age_s=%.0f < ttl=%s",
                                    which,
                                    age_s,
                                    ttl,
                                )
                                sub = snap.subtitle
                                hint = "cached — press r to refresh Reddit/Ollama"
                                sub = f"{sub} · {hint}" if sub else hint
                                return build_dashboard_renderable(
                                    subreddit=self.cli_args.subreddit,
                                    sort=snap.sort,
                                    limit=self.cli_args.limit,
                                    model=self.cli_args.model,
                                    fetched_at=snap.fetched_at,
                                    posts=snap.posts,
                                    ticker_counts=snap.ticker_counts,
                                    ticker_examples=snap.ticker_examples,
                                    digest=snap.digest,
                                    new_count=snap.new_count,
                                    error=snap.err,
                                    subtitle=sub,
                                    digest_as_pending=False,
                                )

                    fetched_at = utc_now()
                    state = load_state_migrated(self.cli_args.state_path)
                    if which == "hot":
                        sort = "hot"
                        state_key = "last_seen_hot"
                        signal_filter = False
                        subtitle = None
                        raw_posts = fetch_posts(
                            self.cli_args.subreddit, sort, self.cli_args.limit
                        )
                        posts = raw_posts
                        filter_note = None
                    else:
                        sort = "new"
                        state_key = "last_seen_new"
                        signal_filter = True
                        raw_posts = fetch_posts(
                            self.cli_args.subreddit, "new", self.cli_args.limit
                        )
                        posts, filter_note = filter_posts_for_new_signals(raw_posts)
                        subtitle = (
                            f"signal-filtered · {filter_note}"
                            if filter_note
                            else "signal-filtered"
                        )

                    last_seen = set(state.get(state_key) or [])
                    ticker_counts = build_ticker_counts(posts, stopwords)
                    ticker_examples = build_ticker_examples(posts, stopwords)
                    new_posts = [p for p in posts if p.id not in last_seen]
                    fund_block = build_ticker_fundamentals_block(
                        ticker_counts,
                        max_symbols=self.cli_args.fundamentals_max,
                        disabled=self.cli_args.no_fundamentals,
                    )
                    prompt = build_digest_prompt(
                        self.cli_args.subreddit,
                        sort,
                        fetched_at,
                        top_posts=posts[:15],
                        ticker_counts=ticker_counts,
                        new_posts=new_posts,
                        feed_kind="new_signals" if signal_filter else "standard",
                        filter_banner=filter_note,
                        ticker_fundamentals=fund_block.strip() or None,
                    )
                    digest = ""
                    err: str | None = None
                    try:
                        digest = run_ollama(
                            self.cli_args.model,
                            prompt,
                            host=self.cli_args.ollama_host,
                            mode=self.cli_args.ollama_mode,
                            timeout_s=self.cli_args.ollama_timeout,
                            capture_stderr=self.cli_args.ollama_capture_stderr,
                        )
                    except Exception as e:
                        digest = ""
                        err = f"ollama: {e}"
                    state[state_key] = list(
                        {*list(last_seen)[:5000], *[p.id for p in posts[:200]]}
                    )
                    state["last_run_utc"] = fetched_at.isoformat()
                    save_state(self.cli_args.state_path, state)

                    self._tab_cache[which] = TabSnapshot(
                        wall_time=utc_now(),
                        fetched_at=fetched_at,
                        posts=posts,
                        ticker_counts=ticker_counts,
                        ticker_examples=ticker_examples,
                        digest=digest,
                        err=err,
                        subtitle=subtitle,
                        sort=sort,
                        new_count=len(new_posts),
                    )

                    return build_dashboard_renderable(
                        subreddit=self.cli_args.subreddit,
                        sort=sort,
                        limit=self.cli_args.limit,
                        model=self.cli_args.model,
                        fetched_at=fetched_at,
                        posts=posts,
                        ticker_counts=ticker_counts,
                        ticker_examples=ticker_examples,
                        digest=digest,
                        new_count=len(new_posts),
                        error=err,
                        subtitle=subtitle,
                        digest_as_pending=False,
                    )

                result = await asyncio.to_thread(run_fetch)
                body.update(result)
            finally:
                self._busy = False

    app = WsbInteractive(args)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
