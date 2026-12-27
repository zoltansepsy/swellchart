import { kindLabel, marketLabel } from '@/features/gaps/format'
import { plainName } from '@/features/instruments/instruments'
import type { GapMarkets } from '@/features/gaps/settings'
import type { Timeframe } from '@/lib/contract'
import type { Gap, GapQuery } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'

export type LedgerKind = 'cme' | 'fvg'
export type LedgerStatus = 'open' | 'filled' | 'all'
export type LedgerColumn =
  'market' | 'kind' | 'date' | 'level' | 'spot' | 'distance' | 'status' | 'fill' | 'age'

export interface LedgerFilters {
  kind: LedgerKind
  /** An instrument key, or 'all'. */
  market: string
  status: LedgerStatus
  fvgTf: Timeframe | 'all'
  /** null: follow display.show_minor_gaps. */
  minor: boolean | null
}

export interface LedgerSort {
  column: LedgerColumn
  dir: 'asc' | 'desc'
}

export const DEFAULT_LEDGER: LedgerFilters = {
  kind: 'cme',
  market: 'all',
  status: 'open',
  fvgTf: 'all',
  minor: null,
}
export const DEFAULT_SORT: LedgerSort = { column: 'date', dir: 'desc' }

export const LEDGER_LIMIT = 1000

export function ledgerQuery(f: LedgerFilters, showMinorSetting: boolean): GapQuery {
  const q: GapQuery = {
    instrument: f.market === 'all' ? undefined : [f.market],
    status:
      f.status === 'open' ? ['open', 'partial'] : f.status === 'filled' ? ['filled'] : undefined,
    hidden: 'visible',
    limit: LEDGER_LIMIT,
  }
  if (f.kind === 'fvg') {
    // All FVGs are tier minor: choosing FVGs shows them whatever the minor switch says.
    q.kind = ['fvg']
    q.tf = f.fvgTf === 'all' ? undefined : [f.fvgTf]
  } else {
    q.kind = ['cme_session', 'maintenance']
    q.tier = (f.minor ?? showMinorSetting) ? undefined : ['primary']
  }
  return q
}

const STATUS_RANK = { open: 1, partial: 2, filled: 3 } as const

type SortKey = string | number | null

function keyOf(g: Gap, column: LedgerColumn, nameFor: (key: string) => string): SortKey {
  switch (column) {
    case 'market':
      return nameFor(g.instrument)
    case 'kind':
      return kindLabel(g)
    case 'date':
      return Date.parse(g.formed_at)
    case 'level':
      return g.fill_target
    case 'spot':
      return g.spot_equivalent?.fill_target ?? null
    case 'distance':
      return g.distance_pct === null ? null : Math.abs(g.distance_pct)
    case 'status':
      return g.tracked ? STATUS_RANK[g.status] : 0
    case 'fill':
      return g.tracked ? g.fill_pct : null
    case 'age':
      return g.age_seconds
  }
}

/** Stable; nulls always last, whatever the direction. */
export function sortGaps(
  gaps: readonly Gap[],
  sort: LedgerSort,
  nameFor: (key: string) => string,
): Gap[] {
  const sign = sort.dir === 'asc' ? 1 : -1
  return gaps
    .map((gap, index) => ({ gap, index, key: keyOf(gap, sort.column, nameFor) }))
    .sort((a, b) => {
      if (a.key === null || b.key === null) {
        if (a.key === b.key) return a.index - b.index
        return a.key === null ? 1 : -1
      }
      const order =
        typeof a.key === 'string' && typeof b.key === 'string'
          ? a.key.localeCompare(b.key)
          : (a.key as number) - (b.key as number)
      return order !== 0 ? sign * order : a.index - b.index
    })
    .map((e) => e.gap)
}

export function marketOptions(
  kind: LedgerKind,
  markets: GapMarkets,
  instruments: readonly Instrument[],
): { value: string; label: string }[] {
  const keys = kind === 'cme' ? markets.cme : markets.fvg
  return [
    { value: 'all', label: 'All markets' },
    ...keys.map((key) => {
      const { symbol, venue } = marketLabel(key, instruments)
      const name = plainName(symbol)
      return { value: key, label: kind === 'fvg' && venue ? `${name}, ${venue}` : name }
    }),
  ]
}

export function isDefaultLedger(f: LedgerFilters): boolean {
  return (
    f.kind === DEFAULT_LEDGER.kind &&
    f.market === DEFAULT_LEDGER.market &&
    f.status === DEFAULT_LEDGER.status &&
    f.fvgTf === DEFAULT_LEDGER.fvgTf &&
    f.minor === DEFAULT_LEDGER.minor
  )
}

/**
 * How the list is drawn in the room it has, not by the size of the window: the full table, a narrow
 * one (no time, no fill bar, words may wrap) or cards, so that no column is ever cut off. The widths
 * are the table's own, measured in the browser. Zero means not measured yet.
 */
export function listFit(width: number, kind: LedgerKind): 'full' | 'narrow' | 'cards' {
  const [full, narrow] = kind === 'cme' ? [980, 720] : [900, 690]
  if (width === 0 || width >= full) return 'full'
  return width >= narrow ? 'narrow' : 'cards'
}
