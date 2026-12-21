/**
 * Followed instruments (personal) and watched instruments (admin).
 * Mirrors backend/src/swellchart/api/watchlist.py; change both together.
 */
import { api } from '@/lib/api'
import type { InstrumentKind } from '@/lib/market'

export interface Watchlist {
  /** Keys of the watched instruments the user follows, in id order. */
  instruments: string[]
}

export interface AdminInstrument {
  key: string
  symbol: string
  venue: string
  kind: InstrumentKind
  tick_size: number
  multiplier: number
  watched: boolean
  /** Analysis settings that name it, e.g. "data.plan_instrument": it cannot be unwatched. */
  required_by: string[]
}

/** The 422 detail of PUT /watchlist. */
export interface WatchlistRefusal {
  code: 'not_watched'
  message: string
}

export const getWatchlist = () => api<Watchlist>('/watchlist')
export const putWatchlist = (keys: string[]) =>
  api<Watchlist>('/watchlist', { method: 'PUT', body: JSON.stringify({ instruments: keys }) })
export const getAllInstruments = () => api<AdminInstrument[]>('/admin/instruments')
export const setWatched = (key: string, watched: boolean) =>
  api<AdminInstrument>(`/admin/instruments/${encodeURIComponent(key)}`, {
    method: 'PUT',
    body: JSON.stringify({ watched }),
  })
