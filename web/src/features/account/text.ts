/**
 * Short texts about the Bybit account. The app shell imports this file, so it imports nothing from a
 * directory the bundle test forbids.
 */
import { formatClock } from '@/lib/format'

/** "just now", "3 min ago", "5 h ago", "3 days ago". */
export function ageText(iso: string, now: number): string {
  const minutes = Math.floor((now - Date.parse(iso)) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  if (hours < 48) return `${hours} h ago`
  return `${Math.floor(hours / 24)} days ago`
}

/** Day and time, whatever day it is: "23 Dec 09:50". */
export const stampText = (iso: string): string => formatClock(iso, new Date(0))

export const upTo8 = new Intl.NumberFormat('en-US', { maximumFractionDigits: 8 })

/**
 * A position's or a fill's size, with its base coin when the symbol names it. Any other symbol
 * gives the bare number: an inverse contract's size is in dollars, so no coin may be named.
 */
export function sizeText(qty: number, symbol: string): string {
  const base = /^(.+?)(USDT|USDC|PERP)$/.exec(symbol)?.[1]
  return base ? `${upTo8.format(qty)} ${base}` : upTo8.format(qty)
}
