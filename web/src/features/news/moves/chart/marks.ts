/** The sudden moves as marks of a chart: which share one, their words and their places. Pure. */
import { TF_SECONDS } from '@/features/chart/candles'
import { crosses } from '@/features/chart/overlays/labels/layout'
import type { Box, Point, SpotLabel } from '@/features/chart/overlays/labels/types'
import type { MarkGroup } from '@/features/news/chart/newsMarks'
import { moveMinutes, moveWords, percent } from '@/features/news/moves/text'
import { formatClock } from '@/lib/format'
import type { PriceMove } from '@/lib/moves'
import type { Timeframe } from '@/lib/contract'

/** A move on the chart: `at` is inside its last minute. */
export interface MoveMark {
  at: string
  move: PriceMove
}

/** Marks closer than this share one. */
export const MOVE_SPACING = 96

export const toMarks = (moves: readonly PriceMove[]): MoveMark[] =>
  // `ended_at` is the close of the last minute: the candle that holds that minute is its candle.
  moves.map((move) => ({ at: new Date(Date.parse(move.ended_at) - 1000).toISOString(), move }))

export type MoveGroup = MarkGroup<MoveMark>

export const groupId = (group: MoveGroup) => `move:${group.marks[0]!.move.id}`

/** "↓ 1.8% in 5 min", or how many. No cause and nothing about what comes next. */
export function markText(group: MoveGroup): string {
  if (group.marks.length > 1) return `${group.marks.length} sudden moves`
  const m = group.marks[0]!.move
  return `${m.direction === 'up' ? '↑' : '↓'} ${percent(m.size)} in ${moveMinutes(m)} min`
}

/** For the list of the chart's marks and the card under the pointer. */
export function markName(group: MoveGroup, now: Date): string {
  if (group.marks.length > 1) return `${group.marks.length} sudden moves`
  const m = group.marks[0]!.move
  return `Sudden move: ${moveWords(m).toLowerCase()}, ${formatClock(m.ended_at, now)}`
}

export interface Where {
  x: (bar: number) => number | null
  /** The pixel heights of a candle's high and low. */
  candle: (bar: number) => { high: number; low: number } | null
  size: () => { width: number; height: number }
  phone?: boolean
}

/** From the candle's end to the label, nearest first: rows off, and to the sides. */
const OFFSETS: readonly (readonly [rows: number, side: number])[] = [
  [1, 0],
  [2, -0.6],
  [2, 0.6],
  [3, 0],
  [3, -1],
  [3, 1],
  [5, -0.6],
  [5, 0.6],
  [7, 0],
]
const ROW = 14
const GAP = 4

/** A line that runs through more candles than this cannot be followed to its own. */
const MAX_CROSSED = 1

/** The nearest point of a box: where the layout ends a label's line. */
const nearestPoint = (from: Point, box: Box): Point => ({
  x: Math.min(Math.max(from.x, box.x), box.x + box.w),
  y: Math.min(Math.max(from.y, box.y), box.y + box.h),
})

/** Whether a line from a mark's candle runs through more than `MAX_CROSSED` other candles. */
function hidden(from: Point, box: Box, bar: number, where: Where): boolean {
  const to = nearestPoint(from, box)
  // Straight up or down: through no candle but its own, and most places are.
  if (to.x === from.x) return false
  const x = where.x(bar)
  const next = where.x(bar + 1)
  if (x === null || next === null || !(next > x)) return false
  const spacing = next - x
  const line = { from, to }
  // A candle's body and a little air, at least the pixel it is drawn with.
  const width = Math.max(1.5, spacing * 0.8)
  const near = Math.min(from.x, line.to.x) - width / 2
  const far = Math.max(from.x, line.to.x) + width / 2
  const last = bar + Math.floor((far - x) / spacing)
  let crossed = 0
  for (let i = bar + Math.ceil((near - x) / spacing); i <= last && crossed <= MAX_CROSSED; i++) {
    const candle = i === bar ? null : where.candle(i)
    if (!candle) continue
    const body = {
      x: x + (i - bar) * spacing - width / 2,
      y: candle.high,
      w: width,
      h: Math.max(1.5, candle.low - candle.high),
    }
    if (crosses(line, body)) crossed++
  }
  return crossed > MAX_CROSSED
}

/**
 * The marks as labels of the chart's layout, which keeps them off candles and other names and
 * counts those without room. The newest of a group gives its place.
 */
export function moveSpots(groups: readonly MoveGroup[], where: Where): SpotLabel[] {
  return groups.map((group, i) => {
    const down = group.marks[0]!.move.direction === 'down'
    const end = () => {
      const x = where.x(group.bar)
      const candle = where.candle(group.bar)
      const { width } = where.size()
      if (x === null || candle === null || x < 0 || x > width) return null
      return { x, candle }
    }
    return {
      id: groupId(group),
      text: markText(group),
      tone: 'muted',
      look: 'outline',
      atNewest: where.phone,
      // Before the news, after the levels and wave counts.
      rank: 15.45 + i / 100_000,
      afterLevels: true,
      places: (w, h) => {
        const at = end()
        if (!at) return []
        const { x, candle } = at
        // Past the end the move went to first, then past the other one.
        const below = OFFSETS.map(([rows, side]) => ({
          x: x - w / 2 + side * w,
          y: candle.low + GAP + (rows - 1) * ROW,
        }))
        const above = OFFSETS.map(([rows, side]) => ({
          x: x - w / 2 + side * w,
          y: candle.high - GAP - h - (rows - 1) * ROW,
        }))
        // A first place that is never taken: a label at any other one gets its line.
        const never = { x: NaN, y: NaN }
        return [never, ...(down ? [...below, ...above] : [...above, ...below])]
      },
      fits: (box) => {
        const at = end()
        if (!at) return true
        const y = box.y < at.candle.high ? at.candle.high : at.candle.low
        return !hidden({ x: at.x, y }, box, group.bar, where)
      },
      // To the end the label stands past, so that the line never runs through its own candle.
      leader: (box) => {
        const at = end()
        return at && { x: at.x, y: box.y < at.candle.high ? at.candle.high : at.candle.low }
      },
    }
  })
}

/** For screen readers; null when there is nothing to say: no move is no note. */
export function movesSummary(
  moves: readonly PriceMove[] | null,
  more: boolean,
  failed: boolean,
  now: Date,
): string | null {
  if (moves === null) return failed ? 'Sudden moves could not be loaded: none is marked.' : null
  const newest = moves[0]
  if (!newest) return null
  // Of the span asked for, which is wider than the view: not all of them have a mark in it.
  const around = 'in and around the time shown'
  const some = more ? `the newest ${moves.length} of those ${around}` : `${moves.length} ${around}`
  return `Sudden moves: ${some}, the newest ${moveWords(newest).toLowerCase()} at ${formatClock(newest.ended_at, now)}.`
}

/** The times a chart shows, in wide steps, so that a pan seldom asks again. */
export function spanOf(
  bars: readonly { time: number }[],
  range: { from: number; to: number },
  timeframe: Timeframe,
): { since: string; until?: string } | null {
  const last = bars.length - 1
  if (last < 0) return null
  const step = TF_SECONDS[timeframe]
  const cell = step * 200
  const iso = (s: number) => new Date(s * 1000).toISOString()
  const at = (i: number) => bars[Math.min(last, Math.max(0, i))]!.time
  const since = iso(Math.floor(at(Math.floor(range.from)) / cell) * cell)
  if (range.to >= last) return { since }
  return { since, until: iso(Math.ceil((at(Math.ceil(range.to)) + step) / cell) * cell) }
}
