# WSB Scrape + Ollama Terminal Digest

A small script that periodically scrapes `r/wallstreetbets`, computes simple ticker/keyword stats, asks your local **Ollama** model for a digest, and renders a readable terminal dashboard.

## Contribution policy (strict)

- **No direct commits to `main`**. Create a branch and open a PR.
- **PRs must pass CI** (Ruff + web lint/build) before merging.
- Install and run `pre-commit` locally to mirror CI.

See [`CONTRIBUTING.md`](CONTRIBUTING.md).

## Requirements

- Python 3.10+
- Ollama installed and running (`ollama serve`)

## Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Dev checks (recommended)

```bash
pip install -r requirements-dev.txt
pre-commit install
pre-commit run --all-files
```

Frontend checks:

```bash
cd web && npm ci && npm run lint && npm run build
```

## Run

**Default** is the **interactive** Textual UI: **1** Popular (hot), **2** New (signal-filtered), **r** refresh, **q** quit.

```bash
python wsb.py
```

**Static** mode: scrolling Rich/Live terminal (the previous default), for loops or when you do not want the TUI:

```bash
python wsb.py --static
```

One-shot (always static — prints once and exits):

```bash
python wsb.py --once
```

Loop in static mode (default **15 minutes** between cycles):

```bash
python wsb.py --static
```

## Useful options

```bash
python wsb.py --static --subreddit wallstreetbets --sort hot --limit 75 --interval-seconds 900 --model gemma3:4b
```

`--sort new` uses a **heuristic filter** (flair, keywords, long selftext) to down-rank gain/loss brag posts; use `--raw-new` to see everything from `/new`.

### Interactive tab caching (Reddit-friendly)

Switching **1 → 2 → 1** does **not** re-hit Reddit or Ollama while that tab’s snapshot is still **fresh** (default **900s**). Cached views show `cached — press r to refresh` in the header. **`r`** forces a full refresh for the current tab.

```bash
python wsb.py --tab-cache-ttl 1800
```

### Ticker fundamentals + `## TickerLens`

Top-mentioned symbols get optional **Yahoo** context via **yfinance** (market cap, last price, rough spot vs 52-week range). The model uses this in **`## TickerLens`** for sizing, extension risk, and caveats—not raw mention counts alone.

```bash
python wsb.py --no-fundamentals
```

### Leaving the UI on the **New** tab

There is **no background polling**. Staying on tab **2** idle does **not** call Reddit again until TTL expires and you switch back to that tab, you press **`r`**, or you restart. Safer for rate limits than auto-refresh loops.

## Notes

- Data source uses Reddit’s public JSON endpoints (no auth) and sets a basic User-Agent.
- State is stored in `wsb_state.json` (created automatically), with separate “seen” sets per sort (e.g. `last_seen_hot`, `last_seen_new`) plus legacy `last_seen_ids` migrated to hot.
- Ollama digests are rendered as **Markdown** in the terminal (headings, lists) when the model returns valid `##` sections; a plain-text colored fallback is used if needed.
- Quote data is **reference-only** (delayed); verify before trading.
