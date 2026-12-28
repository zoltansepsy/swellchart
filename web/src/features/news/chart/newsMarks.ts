/** Which news marks share one glyph on the chart, and what is said about them. Pure. */
import { formatClock } from '@/lib/format'
import type { NewsMark, NewsMarks } from '@/lib/news'

/** No two marks are closer than this: their names, such as "31 news", do not touch. */
export const MIN_SPACING = 64

/** The bars of a cell: the smallest power of two that is at least `MIN_SPACING` pixels wide. */
export function barsPerCell(barSpacing: number): number {
  let bars = 1
  while (bars * barSpacing < MIN_SPACING && bars < 1 << 20) bars *= 2
  return bars
}

export interface MarkGroup<T = NewsMark> {
  /** The bar of its newest mark, where its glyph is: never earlier than any of them. */
  bar: number
  /** Newest first. */
  marks: T[]
}

/**
 * The marks (newest first) as glyphs. Cells of `cellSeconds` are aligned to the epoch; a cell
 * whose glyph would come within `MIN_SPACING` of a newer one (cells are only `barSpacing` apart at
 * their nearest) joins it. All in whole bars, so that scrolling, which only moves the x of a bar,
 * never regroups. A new mark can regroup older ones near it: its cell's glyph moves to its bar.
 * No mark is left out, except one that has no place on the chart.
 */
export function groupMarks<T extends { at: string }>(
  marks: readonly T[],
  cellSeconds: number,
  barSpacing: number,
  toBar: (seconds: number) => number | null,
  spacing = MIN_SPACING,
): MarkGroup<T>[] {
  const cells: { seconds: number; marks: T[] }[] = []
  let cell = NaN
  for (const mark of marks) {
    const seconds = Date.parse(mark.at) / 1000
    const index = Math.floor(seconds / cellSeconds)
    if (index === cell) cells.at(-1)!.marks.push(mark)
    else cells.push({ seconds, marks: [mark] })
    cell = index
  }
  const groups: MarkGroup<T>[] = []
  for (const { seconds, marks: own } of cells) {
    const bar = toBar(seconds)
    if (bar === null) continue
    const newer = groups.at(-1)
    if (newer && (newer.bar - bar) * barSpacing < spacing) newer.marks.push(...own)
    else groups.push({ bar, marks: own })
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
