import { TF_SECONDS } from '@/features/chart/candles'
import { label } from '@/features/help/terms'
import { pctFrom } from '@/features/scenarios/format'
import { parseNumber } from '@/features/settings/form/units'
import type { Timeframe } from '@/lib/contract'
import { decimalsForTick, formatClock, formatPct, formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { SETUP_NAMES, type Journal, type JournalIn, type Plan, type PlanStatus } from '@/lib/plans'
import type { Side, SizingLimit } from '@/lib/sizing'

export function decimalsOf(key: string, instruments: readonly Instrument[] | undefined): number {
  const found = instruments?.find((i) => i.key === key)
  return found ? decimalsForTick(found.tick_size) : 2
}

/** What the analysed series' equivalent level is called beside a perpetual price. */
export function spotLabel(key: string, instruments: readonly Instrument[] | undefined): string {
  const found = instruments?.find((i) => i.key === key)
  if (!found) return 'spot'
  if (found.venue === 'cme') return 'CME'
  return found.kind === 'spot' ? 'spot' : found.symbol
}

export const sideWord = (side: Side) => (side === 'long' ? 'Long' : 'Short')

export function planTitle(plan: Plan): string {
  return `${sideWord(plan.side)} · ${SETUP_NAMES[plan.setup_type]} · ${plan.timeframe}`
}

export const entryKindLabel = (kind: Plan['entry']['kind']) =>
  kind === 'limit' ? 'Limit' : 'Stop order'

/** The signed distance of a level from the plan's entry: "−2.09%". */
export function fromEntry(level: number, entry: number): string {
  return formatPct(pctFrom(level, entry), 2)
}

/** The same distance in words: "2.09% below the entry". */
export function distanceFromEntry(level: number, entry: number): string {
  return `${fromEntry(level, entry).replace(/^[+−-]/, '')} ${level < entry ? 'below' : 'above'} the entry`
}

export const CANDLE_LENGTHS: Record<Timeframe, string> = {
  '15m': '15 min',
  '1h': '1 hour',
  '4h': '4 hour',
  '1d': '1 day',
  '1w': '1 week',
}

/** The perpetual's two coins: "USDT" per "BTC". */
export function coinsOf(symbol: string): { base: string; quote: string } {
  const name = symbol.split('@')[0]!
  const base = name.replace(/USDT?$/, '')
  return { base, quote: name.slice(base.length) }
}

/** Two prices as a range, or one when they are the same (a thrust's target is a single price). */
export function priceRange(
  a: number,
  b: number,
  format: (n: number) => string,
  join = '–',
): string {
  return a === b ? format(a) : `${format(a)}${join}${format(b)}`
}

/** The target zone's edge nearer the entry. */
export function nearEdge(zone: readonly [number, number], side: Side): number {
  return side === 'long' ? Math.min(...zone) : Math.max(...zone)
}

const usd = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

export function formatUsd(value: number): string {
  return usd.format(value).replace('-', '−')
}

/** An unsigned percentage of a fraction: 0.01 → "1.00%". */
export function formatShare(fraction: number, decimals = 2): string {
  return `${(fraction * 100).toFixed(decimals)}%`
}

/** A funding rate, which is small: 0.0001 → "0.0100%". */
export function formatRate(rate: number): string {
  return `${(rate * 100).toFixed(4)}%`.replace('-', '−')
}

/** "0.047 BTC": the base coin is the symbol without its quote. */
export function formatQty(qty: number, symbol: string): string {
  const base = symbol.split('@')[0]!.replace(/USDT?$/, '')
  return `${new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 }).format(qty)} ${base}`
}

/** How many times farther from the entry the liquidation is than the stop. */
export function liqMultiple(plan: Plan): number {
  const e = plan.entry.price.perp
  return Math.abs(e - plan.sizing.liquidation_price) / Math.abs(e - plan.stop.price.perp)
}

function barsLeft(plan: Plan, now: number): number {
  return Math.max(
    0,
    Math.ceil((Date.parse(plan.expires_at) - now) / (TF_SECONDS[plan.timeframe] * 1000)),
  )
}

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`

/** When the plan stops being open, or how it ended. */
export function expiryText(plan: Plan, now: number = Date.now()): string {
  const clock = (iso: string) => formatClock(iso, new Date(now))
  const ended = clock(plan.status_changed_at ?? plan.expires_at)
  switch (plan.status) {
    case 'proposed':
    case 'armed': {
      const bars = barsLeft(plan, now)
      return bars === 0
        ? 'Expires at the next bar close'
        : `Expires in ${plural(bars, 'bar')} · ${clock(plan.expires_at)}`
    }
    case 'taken':
      return 'Taken: open until you log the exit'
    case 'closed':
      return `Closed ${ended}`
    case 'expired':
      return plan.status_reason ? `Expired ${ended} · ${plan.status_reason}` : `Expired ${ended}`
    case 'dismissed':
      return `Dismissed ${ended}`
  }
}

/** The same in the drawer table's narrow column. */
export function expiryShort(plan: Plan, now: number = Date.now()): string {
  if (plan.status === 'proposed' || plan.status === 'armed') {
    const bars = barsLeft(plan, now)
    return bars === 0 ? 'Next close' : plural(bars, 'bar')
  }
  if (plan.status === 'taken') return 'Open'
  return formatClock(plan.status_changed_at ?? plan.expires_at, new Date(now))
}

interface WarningInfo {
  title: string
  /** The lower, the more it can cost: shown first. */
  rank: number
  severe?: true
  /** What the member can do. */
  action?: string
}

const OWN_RANK = 10
const WARNING_INFO: Record<string, WarningInfo> = {
  position_no_stop: {
    title: 'No full stop at Bybit',
    rank: 1,
    severe: true,
    action: 'Swellchart cannot set one. You can set it at Bybit.',
  },
  position_auto_margin: {
    title: 'Auto-add margin is on',
    rank: 2,
    severe: true,
    action: 'You can turn this off at Bybit.',
  },
  position_size_risks_more: {
    title: 'More at risk than planned',
    rank: 3,
    severe: true,
    action: 'Compare the size and the stop at Bybit with this plan.',
  },
  position_stop_differs: {
    title: 'Stop differs from the plan',
    rank: 4,
    action: 'If you moved it on purpose, there is nothing to do.',
  },
  account_not_isolated: {
    title: 'Not isolated margin',
    rank: 5,
    action: 'This plan’s liquidation price does not hold for your account.',
  },
  account_equity_old: {
    title: 'Sized on an old equity',
    rank: 6,
    action: 'The size stays as it was made. Check the connection on the Bybit account page.',
  },
  account_fee_old: { title: 'Old fee rate', rank: 7 },
  gap_beyond_invalidation: { title: 'Open gap beyond the stop', rank: OWN_RANK },
  conflicting_timeframe: { title: 'Conflicting timeframe', rank: OWN_RANK },
  counter_trend: { title: label('against-trend'), rank: OWN_RANK },
  risk_reduced: { title: 'Risk reduced', rank: OWN_RANK },
  funding_rate_assumed: { title: 'Funding rate assumed', rank: OWN_RANK },
}

const UNKNOWN_WARNING: WarningInfo = { title: 'Warning', rank: OWN_RANK + 1 }

export const warningInfo = (code: string): WarningInfo =>
  Object.hasOwn(WARNING_INFO, code) ? WARNING_INFO[code]! : UNKNOWN_WARNING

/** By what can cost most; equal ranks keep the server's order. */
export function sortWarnings<T extends { code: string }>(warnings: readonly T[]): T[] {
  return [...warnings].sort((a, b) => warningInfo(a.code).rank - warningInfo(b.code).rank)
}

export const LIMIT_TEXT: Record<SizingLimit, string> = {
  max_leverage: 'your leverage cap',
  liquidation_safety: 'the liquidation safety rule',
  exchange_max_leverage: "the exchange's maximum leverage for this size",
  exchange_risk_limit: "the exchange's risk limit",
}

/** "≈ $4.10 paid over 3 days at 0.0100% per 8 h". */
export function fundingText(s: Plan['sizing']): string {
  const paid = s.funding_estimate_usd < 0 ? 'received' : 'paid'
  const hold =
    s.holding_hours % 24 === 0
      ? plural(s.holding_hours / 24, 'day')
      : plural(s.holding_hours, 'hour')
  return `≈ ${formatUsd(Math.abs(s.funding_estimate_usd))} ${paid} over ${hold} at ${formatRate(s.funding_rate)} per ${s.funding_interval_hours} h`
}

export interface JournalRow extends Journal {
  label: string
}

/** What each entry records, in the order they were made. */
export function journalLabels(
  journal: readonly Journal[],
  decimals: number,
  side: Side,
): JournalRow[] {
  let taken = false
  // A long is bought and later sold, a short the other way round.
  const [into, out] = side === 'long' ? ['bought at', 'sold at'] : ['sold at', 'bought at']
  const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1)
  return journal.map((j) => {
    const parts: string[] = []
    if (j.taken && !taken) {
      taken = true
      parts.push('Marked taken')
      if (j.fill_price !== null) parts.push(`${into} ${formatPrice(j.fill_price, decimals)}`)
    } else if (j.fill_price !== null) {
      parts.push(`${capital(into)} ${formatPrice(j.fill_price, decimals)}`)
    }
    if (j.exit_price !== null) {
      const word = parts.length === 0 ? capital(out) : out
      parts.push(`${word} ${formatPrice(j.exit_price, decimals)}`)
    }
    if (parts.length === 0) parts.push(j.taken ? 'Note' : 'Note (not taken)')
    return { ...j, label: parts.join(', ') }
  })
}

export type JournalMode = 'take' | 'fill' | 'exit' | 'note'
export type PlanAction = JournalMode | 'dismiss'

export const ACTION_LABELS: Record<PlanAction, string> = {
  take: 'Mark as taken',
  fill: 'Log a fill',
  exit: 'Log the exit',
  note: 'Add a note',
  dismiss: 'Dismiss',
}

export function actionsFor(status: PlanStatus): PlanAction[] {
  switch (status) {
    case 'proposed':
    case 'armed':
      return ['take', 'note', 'dismiss']
    case 'expired':
    case 'dismissed':
      return ['take', 'note']
    case 'taken':
      return ['fill', 'exit', 'note']
    case 'closed':
      return ['note']
  }
}

export const NOTES_MAX = 2000

/**
 * A typed fill or exit price; null when empty, NaN when it is not a number. A comma groups only
 * before exactly three digits ("101,350"), otherwise it is the decimal point ("101350,5").
 */
export const parsePrice = (text: string) => parseNumber(text, { grouping: true })

/** Why a typed price is refused, or null. */
export function priceProblem(price: number): string | null {
  if (Number.isNaN(price)) return 'Could not read the price. Write it like 101350.5'
  if (price <= 0 || !Number.isFinite(price)) return 'Enter a price above 0'
  // More would be sent than the form can show.
  if (Number(price.toFixed(8)) !== price) return 'At most 8 decimals'
  return null
}

/** The number that will be saved, never rounded to the tick. */
export function formatExactPrice(value: number, decimals: number): string {
  return new Intl.NumberFormat('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: 8,
  }).format(value)
}

/** A price this far from the entry (a share of it) is confirmed before it is saved. */
export const FAR_FROM_ENTRY = 0.2

export type JournalResult =
  { ok: true; body: JournalIn } | { ok: false; field: 'price' | 'notes'; message: string }

/** The request for a journal form, or what is wrong with it. Absent values are left out. */
export function journalBody(
  mode: JournalMode,
  status: PlanStatus,
  input: { price: string; notes: string },
): JournalResult {
  const notes = input.notes.trim()
  if (notes.length > NOTES_MAX) {
    return { ok: false, field: 'notes', message: 'Notes are limited to 2,000 characters' }
  }
  if (mode === 'note') {
    if (!notes) return { ok: false, field: 'notes', message: 'Write a note' }
    return { ok: true, body: { taken: status === 'taken' || status === 'closed', notes } }
  }
  const price = parsePrice(input.price)
  const body: JournalIn = { taken: true }
  if (price !== null) {
    const message = priceProblem(price)
    if (message) return { ok: false, field: 'price', message }
    if (mode === 'exit') body.exit_price = price
    else body.fill_price = price
  } else if (mode !== 'take') {
    return { ok: false, field: 'price', message: 'Enter a price above 0' }
  }
  if (notes) body.notes = notes
  return { ok: true, body }
}
