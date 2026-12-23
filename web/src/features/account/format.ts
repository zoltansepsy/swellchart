/**
 * How the Bybit account's figures are written. Only lazily loaded files import this one (it uses
 * features/plans, which stays out of the main bundle).
 */
import { decimalsOf, formatExactPrice } from '@/features/plans/format'
import type { FillKind, MarginMode } from '@/lib/account'
import { formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { upTo8 } from './text'

export { ageText, sizeText, stampText } from './text'

const upTo4 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 4 })
const two = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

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
