import type { QueryKey } from '@tanstack/react-query'
import {
  Activity,
  Bell,
  FlaskConical,
  Gauge,
  Layers,
  ListChecks,
  Milestone,
  Wallet,
  Waves,
  type LucideIcon,
} from 'lucide-react'

import { formatClock } from '@/lib/format'
import { backtestEventHref, describeBacktestEvent, isTrayBacktestEvent } from '@/lib/backtestEvents'
import type { FeedState } from '@/lib/market'
import { describePlanEvent } from '@/lib/plans'
import { queryKeys } from '@/lib/queryKeys'
import type { SelectionKind } from '@/stores/ui'

export const EVENT_TYPES = [
  'scenario',
  'gap',
  'plan',
  'alert',
  'health',
  'backtest',
  'account',
  'road_map',
  'trend_filter',
] as const
export type EventType = (typeof EVENT_TYPES)[number]

/** A row of the `event` table, as Realtime delivers it. */
export interface EventRow {
  id: number
  ts: string
  type: EventType
  ref_id: string | null
  user_id: string | null
  payload: Record<string, unknown>
}

export function isEventRow(value: unknown): value is EventRow {
  if (typeof value !== 'object' || value === null) return false
  const row = value as Record<string, unknown>
  return (
    typeof row.id === 'number' &&
    typeof row.ts === 'string' &&
    typeof row.type === 'string' &&
    (EVENT_TYPES as readonly string[]).includes(row.type) &&
    (row.ref_id === null || typeof row.ref_id === 'string') &&
    (row.user_id === null || typeof row.user_id === 'string') &&
    typeof row.payload === 'object' &&
    row.payload !== null &&
    !Array.isArray(row.payload)
  )
}

/** Query roots refreshed by each event type (see queryKeys). */
export const EVENT_INVALIDATES: Record<EventType, readonly QueryKey[]> = {
  scenario: [queryKeys.scenarios, queryKeys.analysis],
  gap: [queryKeys.gaps, queryKeys.analysis],
  // A plan that changes may change what its Bybit fills can be matched with.
  plan: [queryKeys.plans, queryKeys.matches],
  alert: [queryKeys.alerts],
  // The instruments list carries feed_status: patched at once, then refetched.
  health: [queryKeys.instruments],
  // Not the roots: the curve and the estimate must not refetch with every progress event.
  backtest: [
    [...queryKeys.backtests, 'list'],
    [...queryKeys.backtests, 'run'],
    [...queryKeys.calibration, 'fits'],
  ],
  // A match saved on another device changes a plan's journal and sends only this.
  account: [queryKeys.account, queryKeys.matches, queryKeys.plans],
  road_map: [queryKeys.roadMaps],
  trend_filter: [queryKeys.trendFilter],
}

export const EVENT_META: Record<
  EventType,
  { label: string; icon: LucideIcon; selects: SelectionKind | null }
> = {
  scenario: { label: 'Wave count update', icon: Waves, selects: 'scenario' },
  gap: { label: 'Gap update', icon: Layers, selects: 'gap' },
  plan: { label: 'Trade plan', icon: ListChecks, selects: 'plan' },
  alert: { label: 'Alert', icon: Bell, selects: null },
  health: { label: 'Data feed', icon: Activity, selects: null },
  backtest: { label: 'Backtest', icon: FlaskConical, selects: null },
  account: { label: 'Bybit account', icon: Wallet, selects: null },
  road_map: { label: 'Road map', icon: Milestone, selects: 'roadmap' },
  trend_filter: { label: 'Trend filter', icon: Gauge, selects: null },
}

/**
 * Whether an event is listed in the notification tray. Every type is, but a backtest's steps on
 * the way, account events (every fill and position change is one, and the ones that matter arrive
 * as alerts too) and a road map edit, which only says to read it again.
 */
export function inTray(row: EventRow): boolean {
  if (row.type === 'account') return false
  if (row.type === 'road_map') return row.payload.kind !== 'changed'
  return row.type !== 'backtest' || isTrayBacktestEvent(row.payload)
}

/** The page an event leads to; null when it leads to a selection or nowhere. */
export function eventHref(row: EventRow): string | null {
  return row.type === 'backtest' ? backtestEventHref(row.payload, row.ref_id) : null
}

export interface HealthChange {
  instrument: string
  status: FeedState
  lastBarClose: string | null
  since: string | null
}

const str = (value: unknown): string | null => (typeof value === 'string' ? value : null)

/**
 * Reads a health event: { kind: 'feed', instrument, status: 'live' | 'stale', last_bar_close,
 * since }, with the instrument key also in ref_id. Anything else gives null.
 */
export function parseHealth(row: EventRow): HealthChange | null {
  if (row.type !== 'health') return null
  const { payload } = row
  if (payload.kind !== undefined && payload.kind !== 'feed') return null
  const instrument = str(payload.instrument) ?? row.ref_id
  if (!instrument) return null
  const status = payload.status
  if (status !== 'live' && status !== 'stale') return null
  return {
    instrument,
    status,
    lastBarClose: str(payload.last_bar_close),
    since: str(payload.since),
  }
}

// What happened to a gap, and the payload's time for it.
const GAP_TIMES: Record<string, readonly [verb: string, field: string]> = {
  formed: ['Formed', 'formed_at'],
  partial: ['Entered', 'entered_at'],
  filled: ['Filled', 'filled_at'],
}

/**
 * " Filled 23 Dec 02:11." for a gap event that says when it happened: CME data arrives hours late,
 * so the tray's own time (when it was found) is not when price was there.
 */
function gapEventTime(row: EventRow): string {
  const action = str(row.payload.action)
  const times = row.type === 'gap' && action ? GAP_TIMES[action] : undefined
  if (!times) return ''
  const [verb, field] = times
  const at = str(row.payload[field])
  return at && !Number.isNaN(Date.parse(at)) ? ` ${verb} ${formatClock(at)}.` : ''
}

const CANDLES: Record<string, string> = { '1d': '1 day', '1w': '1 week' }

/** What to do about an event, in one line; null when there is nothing to do. */
export function nextStep(row: EventRow): string | null {
  // "Press to …" only where the row can be pressed.
  if (EVENT_META[row.type].selects && !row.ref_id) return null
  switch (row.type) {
    case 'scenario':
      return 'Press to see the count.'
    case 'gap':
      return row.payload.action === 'removed' ? null : 'Press to see the gap.'
    case 'plan':
      return 'Press to check the plan.'
    case 'road_map':
      return 'Press to see your road map.'
    case 'backtest':
      return eventHref(row) ? 'Press to read the report.' : null
    case 'health':
      return parseHealth(row)?.status === 'stale'
        ? 'Check the price at your exchange before you act.'
        : null
    case 'alert':
      return row.payload.kind === 'telegram_blocked' ? 'Link it again in Settings, Telegram.' : null
    default:
      return null
  }
}

/** "BTCUSDT@binance-spot 4h: count invalidated (…)": the engine's words for a wave count. */
function waveSummary(payload: EventRow['payload'], nameFor: (key: string) => string) {
  const summary = str(payload.summary)
  const key = str(payload.instrument)
  const tf = str(payload.tf)
  if (!summary || !key || !tf || !summary.startsWith(`${key} ${tf}: `)) return null
  const what = summary
    .slice(key.length + tf.length + 3)
    .replace(/^count /, 'wave count ')
    .replace('invalidated', 'invalid')
    .replace('superseded', 'replaced')
  const where = `${nameFor(key)}, ${CANDLES[tf] ?? tf}`
  // A run's summary counts several: "3 new, 10 re-ranked, 2 dropped".
  return /^\d/.test(what) ? `${where} wave counts: ${what}` : `${where}: ${what}`
}

/**
 * A summary with its market's name in front: Bitcoin, ether and the S&P 500 all have gaps and
 * counts, so "CME gap 96,150 is filled" alone does not say which. A summary that begins with the
 * market's key, which is for the machine, has the key replaced.
 */
function namedSummary(row: EventRow, nameFor: (key: string) => string) {
  const summary = str(row.payload.summary)
  const key = str(row.payload.instrument)
  if (!summary || !key) return summary
  if (summary.startsWith(`${key}: `)) return `${nameFor(key)}: ${summary.slice(key.length + 2)}`
  const shared = row.type === 'gap' || row.type === 'scenario'
  return shared ? `${nameFor(key)}: ${summary}` : summary
}

/** The tray's title and detail line. An optional payload.summary wins as the detail. */
export function describeEvent(
  row: EventRow,
  nameFor: (key: string) => string = (key) => key,
): { title: string; detail: string | null } {
  const health = parseHealth(row)
  const title = health
    ? health.status === 'stale'
      ? 'Prices are not arriving'
      : 'Prices arrive again'
    : EVENT_META[row.type].label
  const market = str(row.payload.instrument)
  const planText = row.type === 'plan' ? describePlanEvent(row.payload) : null
  const summary =
    (row.type === 'scenario' ? waveSummary(row.payload, nameFor) : null) ??
    namedSummary(row, nameFor) ??
    (row.type === 'plan'
      ? planText && market
        ? `${nameFor(market)}: ${planText}`
        : planText
      : row.type === 'backtest'
        ? describeBacktestEvent(row.payload, row.ref_id)
        : null)
  if (summary) {
    const when = gapEventTime(row)
    // Real summaries end without a full stop.
    const stop = when && !/[.!?]$/.test(summary) ? '.' : ''
    return { title, detail: summary + stop + when }
  }
  if (health) return { title, detail: nameFor(health.instrument) }
  const key = str(row.payload.instrument) ?? row.ref_id
  if (key) {
    const name = nameFor(key)
    if (name !== key) return { title, detail: name }
  }
  return { title, detail: null }
}
