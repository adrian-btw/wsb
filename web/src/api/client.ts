/**
 * Typed fetch helpers for the Investment Intel FastAPI backend.
 * Dev: set `VITE_API_BASE=/api` and use Vite proxy → http://127.0.0.1:8000
 * Or set `VITE_API_URL=http://127.0.0.1:8000` (no proxy).
 */
const rawBase = import.meta.env.VITE_API_URL?.replace(/\/$/, '') ?? ''
const pathPrefix = import.meta.env.VITE_API_BASE?.replace(/\/$/, '') ?? ''

function url(path: string): string {
  const p = path.startsWith('/') ? path : `/${path}`
  if (rawBase) return `${rawBase}${p}`
  if (pathPrefix) return `${pathPrefix}${p}`
  return p
}

async function parseJson<T>(res: Response): Promise<T> {
  const text = await res.text()
  if (!res.ok) {
    throw new Error(text || `${res.status} ${res.statusText}`)
  }
  if (!text) return undefined as T
  return JSON.parse(text) as T
}

export interface IntelItem {
  id: number
  source_id: number | null
  source_kind?: string | null
  title: string
  url: string
  summary: string | null
  published_at: string | null
  fetched_at: string
  meta_json: Record<string, unknown> | null
}

export interface DigestLatest {
  id: number
  created_at: string
  kind: string
  title: string | null
  body_markdown: string
  meta_json: Record<string, unknown> | null
}

export interface WatchlistRow {
  id: number
  symbol: string
  tags: string
}

export async function getHealth(): Promise<{ status: string; database: string }> {
  const res = await fetch(url('/health'))
  return parseJson(res)
}

export async function listItems(params?: {
  source_kind?: string
  limit?: number
}): Promise<IntelItem[]> {
  const q = new URLSearchParams()
  if (params?.source_kind) q.set('source_kind', params.source_kind)
  if (params?.limit != null) q.set('limit', String(params.limit))
  const qs = q.toString()
  const res = await fetch(url(`/items${qs ? `?${qs}` : ''}`))
  return parseJson(res)
}

export async function getDigestLatest(): Promise<DigestLatest | null> {
  const res = await fetch(url('/digest/latest'))
  return parseJson(res)
}

export async function listWatchlist(): Promise<WatchlistRow[]> {
  const res = await fetch(url('/watchlist'))
  return parseJson(res)
}

export async function addWatchlistEntry(symbol: string, tags: string): Promise<WatchlistRow> {
  const res = await fetch(url('/watchlist'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ symbol, tags }),
  })
  return parseJson(res)
}

export async function removeWatchlistSymbol(symbol: string): Promise<{ deleted: string }> {
  const res = await fetch(url(`/watchlist/${encodeURIComponent(symbol)}`), {
    method: 'DELETE',
  })
  return parseJson(res)
}

export async function refreshRss(): Promise<unknown> {
  const res = await fetch(url('/refresh'), { method: 'POST' })
  return parseJson(res)
}

export async function runWsbDigest(body?: Record<string, unknown>): Promise<unknown> {
  const res = await fetch(url('/digest/wsb/run'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      persist: true,
      ...body,
    }),
  })
  return parseJson(res)
}
