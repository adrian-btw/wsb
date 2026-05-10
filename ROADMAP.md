# Investment Intel — roadmap & operations

North-star framing: prioritize **upstream** signals (earnings materials, 13F-style filings, hyperscaler capex language, supply-chain context, curated high–signal feeds) over headline Reddit sentiment. Reddit remains an **optional** channel.

This file mirrors phased delivery and notes for running the stack legally and reliably.

## Running locally

**Backend** (from repo root, with `.venv` activated):

```bash
uvicorn api.main:app --reload --host 127.0.0.1 --port 8000
```

**Frontend** (`web/`):

```bash
cd web && npm install && npm run dev
```

The Vite dev server proxies `/api/*` to `http://127.0.0.1:8000` (see `web/vite.config.ts`). Alternatively set `VITE_API_URL=http://127.0.0.1:8000` and omit the proxy.

### Environment variables

| Variable | Purpose |
|----------|---------|
| `INTEL_DATABASE_URL` | SQLAlchemy URL (default `sqlite:///./data/intel.db`) |
| `CORS_ORIGINS` | Comma-separated origins for the browser UI (default includes `http://localhost:5173`) |
| `INTEL_RSS_FEEDS` | Comma-separated RSS/Atom URLs merged with RSS source config in DB |
| `INTEL_SEC_USER_AGENT` | **Required** for SEC `data.sec.gov` requests — use a descriptive contact string per SEC fair-access guidelines |

### Rate limits & etiquette

- **SEC EDGAR**: Use a realistic `User-Agent` identifying you; cache responses; avoid tight loops. Prototype endpoints summarize submissions and recent **13F-HR** filing links — not a substitute for full holdings parsing.
- **RSS**: Refresh on a sane cadence; dedupe is by RSS source + entry hash in `items`.
- **Reddit / Ollama**: The WSB digest path reuses `wsb.py`; respect Reddit limits and local Ollama capacity.

### Legal / sourcing guardrails

- Prefer **publisher RSS**, **SEC EDGAR**, and materials you have rights to use.
- Avoid scraping paywalled transcript sites without license/API; treat third-party transcript aggregators as optional integrations behind explicit configuration.

---

## Phase 0 — Skeleton (current baseline)

- FastAPI + SQLite: `sources`, `items`, `watchlist_tickers`, `digest_runs`.
- REST: `GET /health`, `GET /items`, `GET /digest/latest`, watchlist CRUD, `POST /refresh` / `POST /ingest/refresh`, `POST /digest/wsb/run`.
- Vite React UI: unified feed, watchlist, latest digest.

**Exit:** `uvicorn` + `npm run dev` show a non-terminal UI.

---

## Phase 1 — EDGAR + RSS backbone

- Expand EDGAR parsing beyond filing-index prototypes where needed (holdings XML for selected managers or ticker filters).
- RSS ingestion for chosen newsletters/podcasts; digest cites stored snippets.

**Exit:** Feed contains non-Reddit items; digest references ingested text.

---

## Phase 2 — Transcript intelligence

- Transcript acquisition (EDGAR-first where filed; RSS/link ingestion where licensed).
- Chunking + retrieval; structured cues (capex, AI infra, supply chain).

**Exit:** Digest explains *why* using transcript-aligned quotes.

---

## Phase 3 — Graph + alerting

- Expand supply-chain / role tags per ticker; alerts on filings or keyword hits.

**Exit:** Notification path (email/webhook) for high-confidence matches.

---

## Phase 4 — Quality + portfolio loop

- Confidence scoring, human feedback, research tooling (not trading automation).

---

## What not to build early

- A large ML/embeddings platform before ingestion is trustworthy.
- Aggressive scraping without caching.
- Live execution — this stays **research intelligence**.
