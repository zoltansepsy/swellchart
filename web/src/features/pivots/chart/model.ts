import type { UTCTimestamp } from 'lightweight-charts'

import { formatGapDate } from '@/features/gaps/format'
import { formatPrice } from '@/lib/format'
import type { PivotKind, PivotLevel } from '@/lib/pivots'

export interface PivotMark {
  time: UTCTimestamp
  price: number
  kind: PivotKind
  provisional: boolean
}

/** Oldest first; `time` in seconds. */
export function pivotMarks(level: PivotLevel | undefined): PivotMark[] {
  if (!level) return []
  return level.pivots.map((p) => ({
    time: Math.floor(Date.parse(p.ts) / 1000) as UTCTimestamp,
    price: p.price,
    kind: p.kind,
    provisional: p.provisional,
  }))
}

/** "Swing pivots, medium (4atr): 37 shown, last a high at 98,250.00 on 18 Dec; provisional low at 96,100.00." */
export function pivotSummary(level: PivotLevel | undefined, decimals: number): string | null {
  if (!level || level.pivots.length === 0) return null
  const provisional = level.pivots.find((p) => p.provisional)
  const confirmed = level.pivots.filter((p) => !p.provisional)
  const last = confirmed.at(-1)
  const word = (k: PivotKind) => (k === 'H' ? 'high' : 'low')
  let text = `Swing pivots, ${level.sensitivity} (${level.threshold}): ${confirmed.length} shown`
  if (last) {
    text += `, last a ${word(last.kind)} at ${formatPrice(last.price, decimals)} on ${formatGapDate(last.ts).replace(/ \d{4}$/, '')}`
  }
  if (provisional) {
    text += `; provisional ${word(provisional.kind)} at ${formatPrice(provisional.price, decimals)}`
  }
  return `${text}.`
}
