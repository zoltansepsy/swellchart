/** Swing pivots (GET /pivots). Mirrors backend/src/swellchart/api/pivots.py; change both together. */
import { api } from '@/lib/api'
import type { Degree, Timeframe } from '@/lib/contract'

export type Sensitivity = 'coarse' | 'medium' | 'fine'
export const SENSITIVITIES: readonly Sensitivity[] = ['coarse', 'medium', 'fine']
export type PivotKind = 'H' | 'L'

export interface Pivot {
  ts: string
  price: number
  kind: PivotKind
  confirmed_at: string | null
  provisional: boolean
}

export interface PivotLevel {
  sensitivity: Sensitivity
  threshold: string
  degree: Degree
  scale: 'log' | 'linear'
  last_bar: string | null
  /** Oldest first. */
  pivots: Pivot[]
  has_more: boolean
}

export interface PivotsResponse {
  instrument: string
  tf: Timeframe
  as_of: string | null
  levels: PivotLevel[]
}

export interface PivotQuery {
  instrument: string
  tf: Timeframe
  sensitivity?: Sensitivity
  start?: string
  end?: string
  as_of?: string
  limit?: number
}

/** '/pivots?instrument=…&tf=…': parameters in field order; undefined ones are left out. */
export function pivotsPath(q: PivotQuery): string {
  const search = new URLSearchParams()
  const fields = ['instrument', 'tf', 'sensitivity', 'start', 'end', 'as_of', 'limit'] as const
  for (const field of fields) {
    const value = q[field]
    if (value !== undefined) search.append(field, String(value))
  }
  return `/pivots?${search.toString()}`
}

export const fetchPivots = (q: PivotQuery) => api<PivotsResponse>(pivotsPath(q))
