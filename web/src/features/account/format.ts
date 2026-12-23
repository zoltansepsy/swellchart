/**
 * How the Bybit account's figures are written. Only lazily loaded files import this one (it uses
 * features/plans, which stays out of the main bundle).
 */
import { decimalsOf, formatExactPrice } from '@/features/plans/format'
import type { FillKind, MarginMode } from '@/lib/account'
import { formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'

/** "just now", "3 min ago", "5 h ago", "3 days ago". */
export function ageText(iso: string, now: number): string {
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return `${hours} h ago`
  return `${Math.floor(hours / 24)} days ago`
}

const upTo8 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 8 })
const upTo4 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 })
const two = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

/**
 * A position's or a fill's size, with its base coin when the symbol names it. Any other symbol
 * gives the bare number: an inverse contract's size is in dollars, so no coin may be named.
 */
export function sizeText(qty: number, symbol: string): string {
  const base = /^(.+?)(USDT|USDC|PERP)$/.exec(symbol)?.[1]
  return base ? `${upTo8.format(qty)} ${base}` : upTo8.format(qty)
}

const minus = (text: string) => text.replace('-', '−')

export function amountText(value: number | null, coin: string): string {
  if (value === null) return '—'
  const format = Math.abs(value) >= 1 ? upTo4 : upTo8
  return `${minus(format.format(value))} ${coin}`
}

/** A result: "+12.34 USDT", "−12.34 USDT", "0.00 USDT". */
export function signedText(value: number, coin: string): string {
  const text = two.format(Math.abs(value))
  const sign = Number(text.replaceAll(',', '')) === 0 ? '' : value > 0 ? '+' : '−'
  return `${sign}${text} ${coin}`
}

/** A price with its market's decimals; an unknown market's with at least two. */
export function priceText(
  value: number | null,
  instrument: string | null,
  instruments: readonly Instrument[] | undefined,
): string {
  if (value === null) return '—'
  return instrument !== null && instruments?.some((i) => i.key === instrument)
    ? formatPrice(value, decimalsOf(instrument, instruments))
    : formatExactPrice(value, 2)
}

export const MARGIN_MODE: Record<MarginMode, string> = {
  isolated: 'Isolated margin',
  cross: 'Cross margin',
  portfolio: 'Portfolio margin',
}

/** What a fill was, when it was not an ordinary trade. */
export const FILL_KIND: Record<Exclude<FillKind, 'trade'>, string> = {
  adl: 'Auto-deleveraged',
  liquidation: 'Liquidation',
  settlement: 'Settlement',
  block: 'Block trade',
  other: 'Other',
}

const dayFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
})
const dateTimeFormat = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
})

export const dayText = (iso: string): string => dayFormat.format(new Date(iso))
export const dateTimeText = (iso: string): string => dateTimeFormat.format(new Date(iso))

/** Calendar days from now to `iso` in the viewer's time zone, never below 0. For future times. */
export function daysUntil(iso: string, now: number): number {
  const day = (time: number) => {
    const d = new Date(time)
    return Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())
  }
  return Math.max(0, Math.round((day(Date.parse(iso)) - day(now)) / 86_400_000))
}

export const inDays = (days: number): string =>
  days === 0 ? 'today' : days === 1 ? 'tomorrow' : `in ${days} days`
