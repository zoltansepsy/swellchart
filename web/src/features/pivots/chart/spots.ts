/** The names of the swing points, as labels for the layout. Pure. */
import type { SpotLabel } from '@/features/chart/overlays/labels/types'
import type { MarkCard } from '@/features/chart/overlays/marks'
import { formatGapDate } from '@/features/gaps/format'
import type { PivotMark } from '@/features/pivots/chart/model'
import { formatPrice } from '@/lib/format'

/** Clear of the dot. */
const OFF = 5

export const pivotId = (mark: PivotMark) => `pivot:${mark.time}:${mark.kind}`
const name = (mark: PivotMark) => (mark.kind === 'H' ? 'High' : 'Low')

export interface Where {
  x: (time: number) => number | null
  y: (price: number) => number | null
}

/** "High" above and "Low" below its point, the newest first; they are the first to go. */
export function pivotSpots(marks: readonly PivotMark[], where: Where): SpotLabel[] {
  return marks.map((mark, i) => ({
    id: pivotId(mark),
    text: name(mark),
    tone: 'muted',
    look: 'faded',
    rank: 16.5 + (marks.length - i) / 10_000,
    places: (w, h) => {
      const x = where.x(mark.time)
      const y = where.y(mark.price)
      if (x === null || y === null) return []
      return [{ x: x - w / 2, y: mark.kind === 'H' ? y - OFF - h : y + OFF }]
    },
  }))
}

export function pivotCard(
  marks: readonly PivotMark[],
  id: string,
  decimals: number,
): MarkCard | null {
  const mark = marks.find((m) => pivotId(m) === id)
  if (!mark) return null
  const date = formatGapDate(new Date(mark.time * 1000).toISOString())
  return {
    name: `Swing ${name(mark).toLowerCase()}`,
    term: 'swing',
    lines: [
      `${formatPrice(mark.price, decimals)} on ${date}`,
      ...(mark.provisional ? ['Provisional: it can still move.'] : []),
    ],
  }
}
