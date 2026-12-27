import type {
  IChartApi,
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { ViewKey } from '@/features/gaps/chart/viewKey'
import { currentBarSpacing } from '@/features/chart/barSpacing'
import type { ChartColors } from '@/features/chart/colors'
import type { PivotMark } from '@/features/pivots/chart/model'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

interface Point {
  x: number
  y: number
  mark: PivotMark
  provisional: boolean
}

/** Below this bar spacing no swing point is named. */
const NAME_MIN_SPACING = 4

function sameMarks(a: readonly PivotMark[], b: readonly PivotMark[]): boolean {
  if (a === b) return true
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    const p = a[i]!
    const q = b[i]!
    if (
      p.time !== q.time ||
      p.price !== q.price ||
      p.kind !== q.kind ||
      p.provisional !== q.provisional
    ) {
      return false
    }
  }
  return true
}

/** Index of the first mark with time >= t. */
function lowerBound(marks: readonly PivotMark[], t: number): number {
  let lo = 0
  let hi = marks.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (marks[mid]!.time < t) lo = mid + 1
    else hi = mid
  }
  return lo
}

/**
 * The swing pivots as a thin zigzag with dots; the provisional extreme is hollow. Their names are
 * labels (`spots.ts`), for the marks `listen` is told of.
 */
const DASH = [4, 3]
const NO_DASH: number[] = []

export class PivotPrimitive implements ISeriesPrimitive<Time> {
  private marks: readonly PivotMark[] = []
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private points: Point[] = []
  private count = 0
  private readonly viewKey = new ViewKey()
  private onNamed: (marks: readonly PivotMark[]) => void = () => {}
  private told = ''

  /** Told of the marks to name, each time they change, until the returned function is called. */
  listen(onNamed: (marks: readonly PivotMark[]) => void): () => void {
    this.onNamed = onNamed
    this.told = ''
    this.viewKey.reset()
    return () => {
      this.onNamed = () => {}
    }
  }

  setMarks(marks: readonly PivotMark[]): void {
    if (sameMarks(this.marks, marks)) return
    this.marks = marks
    this.viewKey.reset()
    this.param?.requestUpdate()
  }

  applyColors(colors: ChartColors): void {
    this.colors = colors
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>): void {
    this.param = param
    this.viewKey.reset()
  }

  detached(): void {
    this.param = null
    this.viewKey.reset()
    this.count = 0
    this.told = ''
  }

  updateAllViews(): void {
    const param = this.param
    if (!param || this.marks.length === 0) {
      this.count = 0
      this.tell(0)
      return
    }
    const chart = param.chart as IChartApi
    const time = chart.timeScale()
    const range = time.getVisibleLogicalRange()
    const series = param.series
    const firstBar = series.dataByIndex(0)
    // The same inputs as last time (Lightweight Charts asks many times per frame): still right.
    const key = this.viewKey.next
    key.length = 0
    key.push(
      range ? range.from : NaN,
      range ? range.to : NaN,
      time.width(),
      firstBar ? Number(firstBar.time) : NaN,
      series.priceToCoordinate(this.marks[0]!.price) ?? NaN,
      series.priceToCoordinate(this.marks[this.marks.length >> 1]!.price) ?? NaN,
    )
    if (this.viewKey.same()) return
    this.count = 0
    if (!range || !firstBar) return this.tell(0)
    // MismatchDirection.NearestRight (1) and NearestLeft (-1): the bars just inside the view.
    const startBar = series.dataByIndex(Math.floor(range.from), 1) ?? firstBar
    const lastBar = series.dataByIndex(Math.ceil(range.to), -1)
    const startTime = Number(startBar.time)
    const endTime = lastBar ? Number(lastBar.time) : Infinity
    const oldest = Number(firstBar.time)
    // The marks in view, plus one on each side so the zigzag runs off the edges.
    const from = Math.max(0, lowerBound(this.marks, startTime) - 1)
    const to = Math.min(this.marks.length, lowerBound(this.marks, endTime + 1) + 1)
    for (let i = from; i < to; i++) {
      const m = this.marks[i]!
      // Before the first loaded bar a mark would pile up at the left edge.
      if (m.time < oldest) continue
      const index = time.timeToIndex(m.time, false)
      if (index === null) continue
      const x = time.logicalToCoordinate(index as unknown as Logical)
      const y = series.priceToCoordinate(m.price)
      if (x === null || y === null) continue
      let p = this.points[this.count]
      if (!p) {
        p = { x: 0, y: 0, mark: m, provisional: false }
        this.points[this.count] = p
      }
      this.count++
      p.x = x
      p.y = y
      p.mark = m
      p.provisional = m.provisional
    }
    this.tell(time.width(), currentBarSpacing(chart))
  }

  /** The marks in view, at a spacing wide enough to name them. */
  private tell(width: number, spacing = 0): void {
    const named: PivotMark[] = []
    for (let i = 0; spacing >= NAME_MIN_SPACING && i < this.count; i++) {
      const p = this.points[i]!
      if (p.x >= 0 && p.x <= width) named.push(p.mark)
    }
    const told = named.map((m) => `${m.time}${m.kind}${m.price}${m.provisional}`).join()
    if (told === this.told) return
    this.told = told
    this.onNamed(named)
  }

  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => {
      const colors = this.colors
      const n = this.count
      if (!colors || n === 0) return
      target.useMediaCoordinateSpace(({ context }) => {
        // Two paths: the solid segments, then the dashed (provisional) ones; one stroke each.
        context.strokeStyle = colors.tone('muted', 0.7)
        context.lineWidth = 1
        context.beginPath()
        for (let i = 1; i < n; i++) {
          const b = this.points[i]!
          if (b.provisional) continue
          const a = this.points[i - 1]!
          context.moveTo(a.x, a.y)
          context.lineTo(b.x, b.y)
        }
        context.stroke()
        context.setLineDash(DASH)
        context.beginPath()
        for (let i = 1; i < n; i++) {
          const b = this.points[i]!
          if (!b.provisional) continue
          const a = this.points[i - 1]!
          context.moveTo(a.x, a.y)
          context.lineTo(b.x, b.y)
        }
        context.stroke()
        context.setLineDash(NO_DASH)
        const dot = colors.tone('muted')
        context.fillStyle = dot
        context.beginPath()
        for (let i = 0; i < n; i++) {
          const p = this.points[i]!
          if (p.provisional) continue
          context.moveTo(p.x + 2.5, p.y)
          context.arc(p.x, p.y, 2.5, 0, Math.PI * 2)
        }
        context.fill()
        context.strokeStyle = dot
        context.beginPath()
        for (let i = 0; i < n; i++) {
          const p = this.points[i]!
          if (!p.provisional) continue
          context.moveTo(p.x + 2.5, p.y)
          context.arc(p.x, p.y, 2.5, 0, Math.PI * 2)
        }
        context.stroke()
      })
    },
  }
  private readonly view = { zOrder: () => 'normal' as const, renderer: () => this.renderer }
  private readonly views = [this.view]

  paneViews() {
    return this.views
  }
}
