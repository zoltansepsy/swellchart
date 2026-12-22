import type {
  IChartApi,
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { currentBarSpacing } from '@/features/chart/barSpacing'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import type { PivotMark } from '@/features/pivots/chart/model'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

interface Point {
  x: number
  y: number
  kind: 'H' | 'L'
  provisional: boolean
}

const LETTER_MIN_SPACING = 4
const LETTER_GAP = 14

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

/** The swing pivots as a thin zigzag with dots and H/L letters; the provisional extreme is hollow. */
export class PivotPrimitive implements ISeriesPrimitive<Time> {
  private marks: readonly PivotMark[] = []
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private points: Point[] = []
  private count = 0

  setMarks(marks: readonly PivotMark[]): void {
    if (sameMarks(this.marks, marks)) return
    this.marks = marks
    this.param?.requestUpdate()
  }

  applyColors(colors: ChartColors): void {
    this.colors = colors
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>): void {
    this.param = param
  }

  detached(): void {
    this.param = null
    this.count = 0
  }

  updateAllViews(): void {
    this.count = 0
    const param = this.param
    if (!param || this.marks.length === 0) return
    const chart = param.chart as IChartApi
    const time = chart.timeScale()
    const range = time.getVisibleLogicalRange()
    const series = param.series
    const firstBar = series.dataByIndex(0)
    if (!range || !firstBar) return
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
        p = { x: 0, y: 0, kind: 'H', provisional: false }
        this.points[this.count] = p
      }
      this.count++
      p.x = x
      p.y = y
      p.kind = m.kind
      p.provisional = m.provisional
    }
  }

  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => {
      const colors = this.colors
      const n = this.count
      if (!colors || n === 0) return
      const chart = this.param?.chart as IChartApi | undefined
      const spacing = chart ? currentBarSpacing(chart) : 0
      target.useMediaCoordinateSpace(({ context }) => {
        context.strokeStyle = colors.tone('muted', 0.7)
        context.lineWidth = 1
        for (let i = 1; i < n; i++) {
          const a = this.points[i - 1]!
          const b = this.points[i]!
          context.setLineDash(b.provisional ? [4, 3] : [])
          context.beginPath()
          context.moveTo(a.x, a.y)
          context.lineTo(b.x, b.y)
          context.stroke()
        }
        context.setLineDash([])
        const dot = colors.tone('muted')
        context.font = `10px ${CHART_FONT}`
        context.textAlign = 'center'
        let lastHigh = -Infinity
        let lastLow = -Infinity
        for (let i = 0; i < n; i++) {
          const p = this.points[i]!
          context.beginPath()
          context.arc(p.x, p.y, 2.5, 0, Math.PI * 2)
          if (p.provisional) {
            context.strokeStyle = dot
            context.stroke()
          } else {
            context.fillStyle = dot
            context.fill()
          }
          if (spacing < LETTER_MIN_SPACING) continue
          const high = p.kind === 'H'
          if (p.x - (high ? lastHigh : lastLow) < LETTER_GAP) continue
          if (high) lastHigh = p.x
          else lastLow = p.x
          context.fillStyle = dot
          context.textBaseline = high ? 'bottom' : 'top'
          context.fillText(p.kind, p.x, p.y + (high ? -5 : 5))
        }
        context.textAlign = 'start'
      })
    },
  }
  private readonly view = { zOrder: () => 'normal' as const, renderer: () => this.renderer }
  private readonly views = [this.view]

  paneViews() {
    return this.views
  }
}
