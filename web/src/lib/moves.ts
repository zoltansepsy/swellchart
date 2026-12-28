/**
 * Sudden price moves (GET /price-moves). Mirrors backend/src/swellchart/api/moves.py; change both
 * together. Times are ISO strings, sizes fractions (0.015 is 1.5%). The headlines are what was
 * published around that time, not the cause. Context, not a signal.
 */
import { api } from '@/lib/api'
import type { NewsSource, NewsTopic } from '@/lib/news'

export interface MoveHeadline {
  id: number
  source: NewsSource | 'tree'
  name: string
  /** Of a post: the handle. */
  author: string | null
  title: string
  link: string | null
  published_at: string | null
  listed_at: string
  live: boolean
  edited_at: string | null
  topic: NewsTopic
  at_detection: boolean
  /** Further headlines with the same title, left out. */
  similar: number
}

export interface PriceMove {
  id: number
  instrument: string
  direction: 'up' | 'down'
  window_minutes: number
  started_at: string
  /** This, `to_price` and `size`: as when the move was found. */
  ended_at: string
  detected_at: string
  from_price: number
  to_price: number
  size: number
  usual_size: number
  threshold: number
  /** False: not connected all the time; null: not in use. */
  tree_connected: boolean | null
  headlines: MoveHeadline[]
  headlines_left_out: number
}

export interface PriceMoves {
  as_of: string
  /** Newest first. */
  moves: PriceMove[]
  more: boolean
}

export function fetchMoves(
  {
    limit,
    before,
    since,
    until,
  }: {
    limit: number
    before?: number
    /** Of those that ended then or later, and then or earlier. */
    since?: string
    until?: string
  },
  signal?: AbortSignal,
): Promise<PriceMoves> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (before !== undefined) params.set('before', String(before))
  if (since !== undefined) params.set('since', since)
  if (until !== undefined) params.set('until', until)
  return api<PriceMoves>(`/price-moves?${params}`, { signal })
}
