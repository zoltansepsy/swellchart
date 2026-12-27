import { Circle, CircleCheck, CircleDashed, CircleDot, type LucideIcon } from 'lucide-react'

import { plainName, venueLabel } from '@/features/instruments/instruments'
import type { Direction } from '@/lib/contract'
import { decimalsForTick } from '@/lib/format'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'

type KindFields = Pick<Gap, 'kind' | 'tier' | 'tf'>

/** The kind column: "Weekend or holiday", "Saturday pause", "Daily pause", "1h candles". */
export function kindLabel(g: KindFields): string {
  if (g.kind === 'cme_session') return 'Weekend or holiday'
  if (g.kind === 'maintenance') return g.tier === 'primary' ? 'Saturday pause' : 'Daily pause'
  return g.tf ? `${g.tf} candles` : 'Fair value gap'
}

export function kindTitle(g: KindFields): string {
  if (g.kind === 'cme_session') return 'Weekend or holiday close'
  if (g.kind === 'maintenance') {
    return g.tier === 'primary'
      ? "CME's Saturday maintenance window, since 24/7 trading"
      : 'Daily maintenance break'
  }
  return 'Fair value gap'
}

/** Chart labels: "CME", "CME Sat", "CME daily", "FVG". */
export function kindShort(g: KindFields): string {
  if (g.kind === 'cme_session') return 'CME'
  if (g.kind === 'maintenance') return g.tier === 'primary' ? 'CME Sat' : 'CME daily'
  return 'FVG'
}

export const DIRECTION_ARROW: Record<Direction, string> = { up: '↑', down: '↓' }

export function directionWord(d: Direction | null): string {
  return d === 'down' ? 'down' : 'up'
}

export interface StatusInfo {
  label: string
  icon: LucideIcon
  muted: boolean
  title?: string
}

export function statusInfo(g: Pick<Gap, 'status' | 'tracked'>): StatusInfo {
  if (!g.tracked) {
    return {
      label: 'Untracked',
      icon: CircleDashed,
      muted: true,
      title: 'Fill state not computed yet',
    }
  }
  if (g.status === 'filled') return { label: 'Filled', icon: CircleCheck, muted: false }
  if (g.status === 'partial') return { label: 'Partly filled', icon: CircleDot, muted: false }
  return { label: 'Open', icon: Circle, muted: false }
}

export function formatFillPct(fraction: number): string {
  return `${Math.round(fraction * 100)}%`
}

function trim(n: number): string {
  return n.toFixed(1).replace(/\.0$/, '')
}

/** "<1 min", "42 min", "5.5 h", "12 d", "8 mo", "3.2 y". */
export function formatDuration(seconds: number): string {
  if (seconds < 60) return '<1 min'
  const minutes = seconds / 60
  if (minutes < 60) return `${Math.round(minutes)} min`
  const hours = minutes / 60
  if (hours < 48) return `${hours < 10 ? trim(hours) : Math.round(hours)} h`
  const days = hours / 24
  if (days < 60) return `${days < 10 ? trim(days) : Math.round(days)} d`
  if (days < 730) return `${Math.round(days / 30.44)} mo`
  return `${trim(days / 365.25)} y`
}

const WORDS: Record<string, string> = {
  min: 'minute',
  h: 'hour',
  d: 'day',
  mo: 'month',
  y: 'year',
}

/** The same duration with the same rounding, in words: "5.5 hours", "1 day". */
export function durationWords(seconds: number): string {
  if (seconds < 60) return 'less than 1 minute'
  const [n = '', unit = ''] = formatDuration(seconds).split(' ')
  return `${n} ${WORDS[unit] ?? unit}${n === '1' ? '' : 's'}`
}

/** "17 Dec 2018". */
export function formatGapDate(iso: string, timeZone?: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(date)
}

/** "23:01". */
export function formatGapTime(iso: string, timeZone?: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(date)
}

/** The symbol part of an instrument key when the list does not have it: "ES@cme-continuous" → "ES". */
function symbolOf(key: string): string {
  return key.split('@')[0] ?? key
}

export function marketLabel(
  key: string,
  instruments: readonly Instrument[],
): { symbol: string; venue: string } {
  const found = instruments.find((i) => i.key === key)
  if (found) return { symbol: found.symbol, venue: venueLabel(found.venue) }
  return { symbol: symbolOf(key), venue: '' }
}

export function decimalsFor(key: string, instruments: readonly Instrument[]): number {
  const found = instruments.find((i) => i.key === key)
  return found ? decimalsForTick(found.tick_size) : 2
}

/** "BTC session gap up of 17 Dec 2018": the accessible name of a gap. */
export function gapTitle(
  g: Pick<Gap, 'instrument' | 'kind' | 'tier' | 'tf' | 'direction' | 'formed_at'>,
  instruments: readonly Instrument[],
  timeZone?: string,
): string {
  const { symbol } = marketLabel(g.instrument, instruments)
  const noun =
    g.kind === 'cme_session'
      ? 'session gap'
      : g.kind === 'maintenance'
        ? g.tier === 'primary'
          ? 'Saturday-window gap'
          : 'daily-break gap'
        : `${g.tf ?? ''} fair value gap`.trim()
  return `${symbol} ${noun} ${directionWord(g.direction)} of ${formatGapDate(g.formed_at, timeZone)}`
}

/**
 * The name of a gap as a card shows it: "S&P 500 gap, 18 Dec". The year is left out only when it
 * is the year of `asOf`.
 */
export function gapName(
  g: Pick<Gap, 'instrument' | 'kind' | 'formed_at'>,
  instruments: readonly Instrument[],
  asOf: string | number = Date.now(),
  timeZone?: string,
): string {
  const { symbol } = marketLabel(g.instrument, instruments)
  const noun = g.kind === 'fvg' ? 'fair value gap' : 'gap'
  const full = formatGapDate(g.formed_at, timeZone)
  const year = formatGapDate(new Date(asOf).toISOString(), timeZone).slice(-5)
  return `${plainName(symbol)} ${noun}, ${full.endsWith(year) ? full.slice(0, -5) : full}`
}

/** What kind of gap it is and which way price jumped, as one sentence. */
export function gapSentence(g: Pick<Gap, 'kind' | 'tier' | 'tf' | 'direction'>): string {
  const way = g.direction ? ` ${g.direction}` : ''
  if (g.kind === 'fvg') return `Gap${way} on ${g.tf ?? 'shorter'} candles.`
  if (g.kind === 'cme_session') return `Gap${way} over a weekend or holiday.`
  return g.tier === 'primary' ? `Gap${way} in the Saturday pause.` : `Gap${way} in the daily pause.`
}
