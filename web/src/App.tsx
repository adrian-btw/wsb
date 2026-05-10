import { useCallback, useEffect, useState } from 'react'
import './App.css'
import type { DigestLatest, IntelItem, WatchlistRow } from './api/client'
import {
  addWatchlistEntry,
  getDigestLatest,
  listItems,
  listWatchlist,
  refreshRss,
  removeWatchlistSymbol,
  runWsbDigest,
} from './api/client'

type Tab = 'feed' | 'watchlist' | 'digest'

function App() {
  const [tab, setTab] = useState<Tab>('feed')
  const [error, setError] = useState<string | null>(null)
  const [items, setItems] = useState<IntelItem[]>([])
  const [itemsLoading, setItemsLoading] = useState(false)
  const [sourceFilter, setSourceFilter] = useState<string>('')
  const [digest, setDigest] = useState<DigestLatest | null>(null)
  const [digestLoading, setDigestLoading] = useState(false)
  const [watchlist, setWatchlist] = useState<WatchlistRow[]>([])
  const [wlSymbol, setWlSymbol] = useState('')
  const [wlTags, setWlTags] = useState('')
  const [refreshBusy, setRefreshBusy] = useState(false)
  const [wsbBusy, setWsbBusy] = useState(false)

  const loadItems = useCallback(async () => {
    setItemsLoading(true)
    setError(null)
    try {
      const rows = await listItems({
        source_kind: sourceFilter || undefined,
        limit: 200,
      })
      setItems(rows)
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setItemsLoading(false)
    }
  }, [sourceFilter])

  const loadDigest = useCallback(async () => {
    setDigestLoading(true)
    setError(null)
    try {
      setDigest(await getDigestLatest())
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setDigestLoading(false)
    }
  }, [])

  const loadWatchlist = useCallback(async () => {
    setError(null)
    try {
      setWatchlist(await listWatchlist())
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }, [])

  useEffect(() => {
    void loadItems()
  }, [loadItems])

  useEffect(() => {
    if (tab === 'digest') void loadDigest()
    if (tab === 'watchlist') void loadWatchlist()
  }, [tab, loadDigest, loadWatchlist])

  async function onRefreshRss() {
    setRefreshBusy(true)
    setError(null)
    try {
      await refreshRss()
      await loadItems()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setRefreshBusy(false)
    }
  }

  async function onRunWsb() {
    setWsbBusy(true)
    setError(null)
    try {
      await runWsbDigest({})
      await loadDigest()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    } finally {
      setWsbBusy(false)
    }
  }

  async function onAddWatchlist(e: React.FormEvent) {
    e.preventDefault()
    if (!wlSymbol.trim()) return
    setError(null)
    try {
      await addWatchlistEntry(wlSymbol.trim(), wlTags.trim())
      setWlSymbol('')
      setWlTags('')
      await loadWatchlist()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  async function onDeleteSymbol(sym: string) {
    setError(null)
    try {
      await removeWatchlistSymbol(sym)
      await loadWatchlist()
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  return (
    <div className="app">
      <header className="header">
        <h1>Investment Intel</h1>
        <nav className="nav" aria-label="Primary">
          <button
            type="button"
            className={tab === 'feed' ? 'active' : ''}
            onClick={() => setTab('feed')}
          >
            Feed
          </button>
          <button
            type="button"
            className={tab === 'watchlist' ? 'active' : ''}
            onClick={() => setTab('watchlist')}
          >
            Watchlist
          </button>
          <button
            type="button"
            className={tab === 'digest' ? 'active' : ''}
            onClick={() => setTab('digest')}
          >
            Digest
          </button>
        </nav>
      </header>

      {error ? (
        <div className="banner error" role="alert">
          {error}
        </div>
      ) : null}

      {tab === 'feed' ? (
        <section className="panel">
          <div className="toolbar">
            <label>
              Source{' '}
              <select
                value={sourceFilter}
                onChange={(e) => setSourceFilter(e.target.value)}
              >
                <option value="">All</option>
                <option value="rss">RSS</option>
                <option value="reddit">Reddit</option>
                <option value="edgar">EDGAR</option>
              </select>
            </label>
            <button type="button" onClick={() => void loadItems()} disabled={itemsLoading}>
              {itemsLoading ? 'Loading…' : 'Reload'}
            </button>
            <button type="button" onClick={() => void onRefreshRss()} disabled={refreshBusy}>
              {refreshBusy ? 'Refreshing RSS…' : 'Refresh RSS'}
            </button>
          </div>
          <div className="table-wrap">
            <table className="items-table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Source</th>
                  <th>Title</th>
                </tr>
              </thead>
              <tbody>
                {items.map((it) => (
                  <tr key={it.id}>
                    <td className="muted">{formatWhen(it)}</td>
                    <td>{it.source_kind ?? '—'}</td>
                    <td>
                      <a href={it.url} target="_blank" rel="noreferrer">
                        {it.title}
                      </a>
                      {it.summary ? (
                        <p className="snippet muted">{stripHtml(it.summary)}</p>
                      ) : null}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!itemsLoading && items.length === 0 ? (
              <p className="muted empty-hint">
                No items yet. Set <code>INTEL_RSS_FEEDS</code> or use defaults, then click
                &quot;Refresh RSS&quot;.
              </p>
            ) : null}
          </div>
        </section>
      ) : null}

      {tab === 'watchlist' ? (
        <section className="panel">
          <form className="wl-form" onSubmit={onAddWatchlist}>
            <input
              placeholder="Ticker (e.g. NVDA)"
              value={wlSymbol}
              onChange={(e) => setWlSymbol(e.target.value)}
              aria-label="Symbol"
            />
            <input
              placeholder="Tags (comma-separated: gpu, power)"
              value={wlTags}
              onChange={(e) => setWlTags(e.target.value)}
              aria-label="Tags"
            />
            <button type="submit">Add / update</button>
          </form>
          <ul className="wl-list">
            {watchlist.map((w) => (
              <li key={w.id}>
                <strong>{w.symbol}</strong>
                {w.tags ? <span className="muted"> · {w.tags}</span> : null}
                <button
                  type="button"
                  className="linkish"
                  onClick={() => void onDeleteSymbol(w.symbol)}
                >
                  Remove
                </button>
              </li>
            ))}
          </ul>
          {watchlist.length === 0 ? (
            <p className="muted empty-hint">No tickers yet. Add symbols above.</p>
          ) : null}
        </section>
      ) : null}

      {tab === 'digest' ? (
        <section className="panel digest-panel">
          <div className="toolbar">
            <button type="button" onClick={() => void loadDigest()} disabled={digestLoading}>
              {digestLoading ? 'Loading…' : 'Reload digest'}
            </button>
            <button type="button" onClick={() => void onRunWsb()} disabled={wsbBusy}>
              {wsbBusy ? 'Running WSB digest…' : 'Run WSB digest (Ollama)'}
            </button>
          </div>
          <p className="muted small">
            WSB digest calls your local Ollama like <code>python wsb.py --static --once</code>.
          </p>
          {digest ? (
            <article className="digest-body">
              <header className="digest-meta">
                <span className="pill">{digest.kind}</span>
                <time dateTime={digest.created_at}>{digest.created_at}</time>
                {digest.title ? <span> · {digest.title}</span> : null}
              </header>
              <pre className="digest-pre">{digest.body_markdown}</pre>
            </article>
          ) : (
            <p className="muted empty-hint">
              No digest runs stored yet. Run WSB digest or ingest EDGAR snapshot via API.
            </p>
          )}
        </section>
      ) : null}
    </div>
  )
}

function formatWhen(it: IntelItem): string {
  const raw = it.published_at || it.fetched_at
  try {
    return new Date(raw).toLocaleString()
  } catch {
    return raw
  }
}

function stripHtml(html: string): string {
  const doc = new DOMParser().parseFromString(html, 'text/html')
  const t = doc.body.textContent?.trim() ?? html
  return t.length > 280 ? `${t.slice(0, 280)}…` : t
}

export default App
