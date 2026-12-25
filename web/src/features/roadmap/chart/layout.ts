/** Where a road map's boxes, path and labels go. Pure: no chart, times in unix seconds. */
import { TF_SECONDS } from '@/features/chart/candles'
import type { Direction, Timeframe } from '@/lib/contract'
import type { RoadMap, RoadMapStage } from '@/lib/roadMaps'

const DAY = 86_400

export const seconds = (iso: string) => Math.floor(Date.parse(iso) / 1000)
/** A date's midnight, UTC. */
const dateSeconds = (date: string) => seconds(`${date}T00:00:00Z`)

export type StageState = 'done' | 'active' | 'ahead'

export interface StageBox {
  number: number
  low: number | null
  high: number | null
  direction: Direction
  state: StageState
  from: number
  /** Null: to the right edge. */
  to: number | null
}

/** The stage the map is at: also a cancelled map's, where it stopped. */
export function currentNumber(map: RoadMap): number | null {
  if (map.status === 'done') return null
  return map.stages.find((s) => s.done_at === null)?.number ?? null
}

export function stageBoxes(map: RoadMap, lastTime: number): StageBox[] {
  const current = currentNumber(map)
  const boxes: StageBox[] = []
  for (const [i, stage] of map.stages.entries()) {
    const starts = stage.window_from === null ? null : dateSeconds(stage.window_from)
    const entered = stage.entered_at === null ? null : seconds(stage.entered_at)
    const begun = entered ?? seconds(map.created_at)
    let from: number
    let to: number | null
    if (stage.done_at !== null) {
      to = seconds(stage.done_at)
      from = starts ?? begun
      // Reached before its window: the box starts where price was.
      if (from >= to) from = begun
    } else {
      from = starts ?? boxes.at(-1)?.to ?? lastTime
      const next = map.stages[i + 1]?.window_from
      to =
        stage.window_to !== null
          ? dateSeconds(stage.window_to) + DAY
          : next
            ? dateSeconds(next)
            : null
    }
    if (to !== null && to <= from) to = from + DAY
    // A cancelled map has no active stage: nothing is highlighted or pointed at.
    const active = map.status === 'active' && stage.number === current
    const state = stage.done_at !== null ? 'done' : active ? 'active' : ('ahead' as const)
    const { number, low, high, direction } = stage
    boxes.push({ number, low, high, direction, state, from, to })
  }
  return boxes
}

export interface PathPoint {
  time: number
  price: number
}

export interface AheadPoint {
  number: number
  /** Null: no date says where; spread between its neighbours. */
  time: number | null
}

export interface RoadPath {
  /** Where price turned, oldest first. */
  past: PathPoint[]
  now: PathPoint
  ahead: AheadPoint[]
}

const middle = (s: RoadMapStage) =>
  s.low !== null && s.high !== null ? (s.low + s.high) / 2 : (s.low ?? s.high)!

export function pathPoints(map: RoadMap, last: PathPoint): RoadPath {
  const past: PathPoint[] = []
  const ahead: AheadPoint[] = []
  let right = last.time
  for (const stage of map.stages) {
    if (stage.extreme !== null && stage.extreme_at !== null) {
      past.push({ time: seconds(stage.extreme_at), price: stage.extreme })
    } else if (stage.done_at !== null) {
      past.push({ time: seconds(stage.done_at), price: middle(stage) })
    }
    if (map.status !== 'active' || stage.done_at !== null || stage.entered_at !== null) continue
    const from = stage.window_from === null ? null : dateSeconds(stage.window_from)
    const to = stage.window_to === null ? null : dateSeconds(stage.window_to) + DAY
    const mid = from !== null && to !== null ? (from + to) / 2 : (from ?? to)
    const time = mid !== null && (to === null || to > last.time) && mid > right ? mid : null
    if (time !== null) right = time
    ahead.push({ number: stage.number, time })
  }
  return { past, now: last, ahead }
}

/** Unknown x's are spread evenly between the known ones; the last one, if unknown, is at `endX`. */
export function fillX(xs: readonly (number | null)[], startX: number, endX: number): number[] {
  const out: number[] = []
  let left = startX
  for (let i = 0; i < xs.length;) {
    const x = xs[i]
    if (x !== null && x !== undefined) {
      out.push(x)
      left = x
      i++
      continue
    }
    let j = i
    while (j < xs.length && xs[j] === null) j++
    const found = j < xs.length ? xs[j]! : null
    const count = j - i
    const right = found ?? Math.max(endX, left + 40 * count)
    // Between two known x's the last unknown one stops short of the right one.
    const parts = found === null ? count : count + 1
    for (let k = 1; k <= count; k++) out.push(left + ((right - left) * k) / parts)
    left = out.at(-1)!
    i = j
  }
  return out
}

export interface LabelItem {
  number: number
  active: boolean
  box: { x1: number; y1: number; x2: number; y2: number }
  /** The full label's size. */
  width: number
  height: number
}

export interface PlacedLabel {
  number: number
  x: number
  y: number
  width: number
  height: number
  /** Only the number: there was no room for the words. */
  compact: boolean
}

const MARGIN = 4
export const COMPACT = 16

/** The active stage's label first, then by number: inside its box, above or below it. */
export function placeLabels(
  items: readonly LabelItem[],
  pane: { width: number; height: number },
): PlacedLabel[] {
  const placed: PlacedLabel[] = []
  const order = [...items].sort(
    (a, b) => Number(b.active) - Number(a.active) || a.number - b.number,
  )
  const free = (x: number, y: number, w: number, h: number) =>
    y >= MARGIN &&
    y + h <= pane.height - MARGIN &&
    placed.every((p) => x >= p.x + p.width || p.x >= x + w || y >= p.y + p.height || p.y >= y + h)
  for (const { number, box, width, height } of order) {
    if (box.x2 < 0 || box.x1 > pane.width) continue
    for (const compact of [false, true]) {
      const w = compact ? COMPACT : width
      const h = compact ? COMPACT : height
      const x = Math.max(MARGIN, Math.min(box.x1 + MARGIN, pane.width - w - MARGIN))
      const inside = box.y2 - box.y1 >= h + 2 * MARGIN ? [box.y1 + MARGIN] : []
      const y = [...inside, box.y1 - h - 2, box.y2 + 2].find((at) => free(x, at, w, h))
      if (y === undefined) continue
      placed.push({ number, x, y, width: w, height: h, compact })
      break
    }
  }
  return placed
}

export type RoadTimeframe = '4h' | '1d' | '1w'
export const ROAD_TIMEFRAMES: readonly Timeframe[] = ['4h', '1d', '1w']
/** The least a bar can be narrowed to and stay readable as a shape, in px. */
const MIN_BAR_PX = 0.6

/** How many bars the whole map needs on `tf`: what is behind, ahead and to spare. */
function spans(tf: Timeframe, stages: readonly RoadMapStage[], lastTime: number) {
  const step = TF_SECONDS[tf]
  let latest = -Infinity
  let undated = 0
  for (const s of stages) {
    const end = s.window_to
      ? dateSeconds(s.window_to) + DAY
      : s.window_from
        ? dateSeconds(s.window_from)
        : null
    if (end === null) undated++
    else {
      latest = Math.max(latest, end)
      undated = 0
    }
  }
  const dated = latest > lastTime ? (latest - lastTime) / step : 60
  const future = dated * (1 + 0.15 * undated)
  const pad = Math.max(8, 0.12 * future)
  return { history: Math.max(40, 0.4 * future + pad), future, pad }
}

/** The current timeframe if it is 4h, 1d or 1w and holds the map, else the first coarser one that
 * does, else 1w. */
export function fitTimeframe({
  stages,
  lastTime,
  width,
  current,
}: {
  stages: readonly RoadMapStage[]
  lastTime: number
  width: number
  current: Timeframe
}): Timeframe {
  const found = ROAD_TIMEFRAMES.filter((tf) => TF_SECONDS[tf] >= TF_SECONDS[current]).find((tf) => {
    const { history, future, pad } = spans(tf, stages, lastTime)
    return (history + future + pad) * MIN_BAR_PX <= width
  })
  return found ?? '1w'
}

/** The whole map as logical indexes. */
export function fitRange(
  tf: Timeframe,
  stages: readonly RoadMapStage[],
  lastTime: number,
  lastIndex: number,
): { from: number; to: number } {
  const { history, future, pad } = spans(tf, stages, lastTime)
  return { from: lastIndex - history, to: lastIndex + future + pad }
}

/** All the zones' prices; an open end counts as 25% beyond its near edge. */
export function priceRange(stages: readonly Pick<RoadMapStage, 'low' | 'high'>[]) {
  let min = Infinity
  let max = -Infinity
  for (const { low, high } of stages) {
    min = Math.min(min, low ?? high! * 0.75)
    max = Math.max(max, high ?? low! * 1.25)
  }
  return { min, max }
}
