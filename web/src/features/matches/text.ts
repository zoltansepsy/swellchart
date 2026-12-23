/** A match in a line or two. The app shell imports this file (see queries.ts). */
import { sizeText, stampText } from '@/features/account/text'
import { decimalsFor } from '@/features/gaps/format'
import { formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import type { Match } from '@/lib/matches'

export const sideName = (side: Match['side']) => (side === 'long' ? 'Long' : 'Short')

export const symbolOfMatch = (m: Match) => m.instrument.split('@')[0]!

/** Whether the only news of an update is that the position is closed. */
export function isClosing(m: Match): boolean {
  if (m.state !== 'update' || m.exit_price === null) return false
  // An older API does not say which fills are new: then the exit is what is named.
  return !m.fills.some((f) => f.linked === false)
}

export function matchTitle(m: Match): string {
  if (m.plan_id === null) return 'A trade without a plan'
  if (isClosing(m)) return `Plan #${m.plan_id}: trade closed`
  if (m.state === 'update') return `More fills for plan #${m.plan_id}`
  return `Is this your plan #${m.plan_id}?`
}

export function matchLine(m: Match, instruments: readonly Instrument[] = []): string {
  const symbol = symbolOfMatch(m)
  const start = `${sideName(m.side)} ${symbol} · ${sizeText(m.qty, symbol)}`
  const price = (n: number) => formatPrice(n, decimalsFor(m.instrument, instruments))
  return isClosing(m)
    ? `${start} · out @ ${price(m.exit_price!)}`
    : `${start} @ ${price(m.fill_price)}`
}

export const openedText = (m: Match) => `Opened ${stampText(m.opened_at)}`
