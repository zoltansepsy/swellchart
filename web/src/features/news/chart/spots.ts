/** The news marks, as labels for the layout. Pure. */
import { ABOVE_RELEASES } from '@/features/chart/overlays/bottomBand'
import type { SpotLabel } from '@/features/chart/overlays/labels/types'
import type { MarkGroup } from '@/features/news/chart/newsMarks'
import { groupId } from '@/features/news/chart/NewsPrimitive'

export const newsName = (count: number) => `${count} news`

export interface Where {
  x: (bar: number) => number | null
  size: () => { width: number; height: number }
  /** A phone names a mark also next to the newest candle, where its scale keeps a row for it. */
  phone?: boolean
}

/**
 * How many headlines, above the release names; the newest first where there is no room. Without
 * room for "9 news" the mark is left out and counted: a bare number says nothing.
 */
export function newsSpots(groups: readonly MarkGroup[], where: Where): SpotLabel[] {
  return groups.map((group, i) => ({
    id: groupId(group),
    text: newsName(group.marks.length),
    tone: 'muted',
    look: 'outline',
    atNewest: where.phone,
    rank: 15.5 + i / 10_000,
    places: (w, h) => {
      const x = where.x(group.bar)
      const { width, height } = where.size()
      if (x === null || x < 0 || x > width) return []
      return [{ x: x - w / 2, y: height - ABOVE_RELEASES - h }]
    },
  }))
}
