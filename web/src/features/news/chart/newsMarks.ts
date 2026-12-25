/** Which news marks share one glyph on the chart, and what is said about them. Pure. */
import { formatClock } from '@/lib/format'
import type { NewsMark, NewsMarks } from '@/lib/news'

/** No two glyphs are closer than this, so that they stay readable at every zoom. */
export const MIN_SPACING = 28

/** The bars of a cell: the smallest power of two that is at least `MIN_SPACING` pixels wide. */
export function barsPerCell(barSpacing: number): number {
  let bars = 1
  while (bars * barSpacing < MIN_SPACING && bars < 1 << 20) bars *= 2
  return bars
}

export interface MarkGroup {
  /** Where its glyph is: the bar of its newest mark, so never earlier than any of them. */
  x: number
  /** Newest first. */
  marks: NewsMark[]
}

/**
 * The marks (newest first) as glyphs. Cells of `cellSeconds` are aligned to the epoch, so that
 * scrolling and new marks leave the older ones as they are; a cell whose glyph would still come
 * within `MIN_SPACING` of a newer one (a closed market's bars are not evenly spaced in time) joins
 * it. No mark is left out, except one that has no place on the chart. Pass every mark, not only
 * those in view: then the groups do not change while the chart is scrolled.
 */
export function groupMarks(
  marks: readonly NewsMark[],
  cellSeconds: number,
  toX: (seconds: number) => number | null,
): MarkGroup[] {
  const cells: { seconds: number; marks: NewsMark[] }[] = []
  let cell = NaN
  for (const mark of marks) {
    const seconds = Date.parse(mark.at) / 1000
    const index = Math.floor(seconds / cellSeconds)
    if (index === cell) cells.at(-1)!.marks.push(mark)
    else cells.push({ seconds, marks: [mark] })
    cell = index
  }
  const groups: MarkGroup[] = []
  for (const { seconds, marks: own } of cells) {
    const x = toX(seconds)
    if (x === null) continue
    const newer = groups.at(-1)
    if (newer && newer.x - x < MIN_SPACING) newer.marks.push(...own)
    else groups.push({ x, marks: own })
  }
  return groups
}

/** For screen readers: how many marks, since when, and the newest. */
export function newsSummary({ marks, since, official_only, as_of }: NewsMarks): string | null {
  if (since === null) return null
  const now = new Date(as_of)
  const which = official_only ? 'News marks, official sources only' : 'News marks'
  const from = formatClock(since, now)
  const newest = marks[0]
  if (!newest) return `${which}: none since ${from}.`
  return `${which}: ${marks.length} since ${from}, the newest from ${newest.name} at ${formatClock(newest.at, now)}.`
}
