import type {
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import type { PositionDrawing } from './drawing'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const HIT = 4
const FONT_SIZE = 11
export const PILL_HEIGHT = 14
/** Pills that would overlap are moved down in steps of this. */
export const PILL_STEP = 16

/** As PlanPrimitive's: User Timing around `fn` when the perf story asks for it. */
function measured(name: string, fn: () => void) {
  if (!(globalThis as { __posPerf?: boolean }).__posPerf) {
    fn()
    return
  }
  const start = performance.now()
  fn()
  performance.measure(name, { start, end: performance.now() })
}

/**
 * The open position's lines across the whole pane, each with a filled pill at the right. It does
 * not move the price scale: a far liquidation price must not squeeze the candles. Coordinates are
 * computed in updateAllViews into preallocated arrays.
 */
export class PositionPrimitive implements ISeriesPrimitive {
  private drawing: PositionDrawing | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private paneWidth = 0
  private lineY = new Float64Array(0)
  private pillY = new Float64Array(0)
  /** The lines from the highest price down: the order their pills are stacked in. */
  private order = new Int32Array(0)

  private readonly lineRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('pos:draw', () => this.drawLines(target)),
  }
  private readonly pillRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('pos:draw', () => this.drawPills(target)),
  }
  private readonly views = [
    { zOrder: () => 'normal' as const, renderer: () => this.lineRenderer },
    { zOrder: () => 'top' as const, renderer: () => this.pillRenderer },
  ]

  /** The same object is a no-op. */
  setDrawing(drawing: PositionDrawing | null) {
    if (drawing === this.drawing) return
    this.drawing = drawing
    const lines = drawing?.lines ?? []
    this.lineY = new Float64Array(lines.length).fill(NaN)
    this.pillY = new Float64Array(lines.length).fill(NaN)
    this.order = Int32Array.from(lines.map((_, i) => i)).sort(
      (a, b) => lines[b]!.price - lines[a]!.price,
    )
    this.param?.requestUpdate()
  }

  applyColors(colors: ChartColors) {
    this.colors = colors
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>) {
    this.param = param
  }

  detached() {
    this.param = null
  }

  updateAllViews() {
    measured('pos:updateAllViews', () => this.layout())
  }

  private layout() {
    const param = this.param
    const drawing = this.drawing
    if (!param || !drawing) return
    this.paneWidth = param.chart.timeScale().width()
    for (let i = 0; i < drawing.lines.length; i++) {
      this.lineY[i] = param.series.priceToCoordinate(drawing.lines[i]!.price) ?? NaN
    }
    let last = -Infinity
    for (let k = 0; k < this.order.length; k++) {
      const i = this.order[k]!
      const y = this.lineY[i]!
      if (Number.isNaN(y)) {
        this.pillY[i] = NaN
        continue
      }
      last = y - last < PILL_STEP ? last + PILL_STEP : y
      this.pillY[i] = last
    }
  }

  /** Where the pills are, for tests. */
  get pillPositions(): readonly number[] {
    return Array.from(this.pillY)
  }

  private drawLines(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing) return
    target.useBitmapCoordinateSpace(
      ({ context, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
        const right = Math.round(this.paneWidth * h)
        for (let i = 0; i < drawing.lines.length; i++) {
          const y = this.lineY[i]!
          if (Number.isNaN(y)) continue
          const line = drawing.lines[i]!
          context.strokeStyle = colors.tone(line.tone)
          context.lineWidth = Math.max(1, Math.round(line.width * v))
          context.setLineDash(line.dash.map((d) => d * h))
          context.beginPath()
          context.moveTo(0, Math.round(y * v))
          context.lineTo(right, Math.round(y * v))
          context.stroke()
        }
        context.setLineDash([])
      },
    )
  }

  private drawPills(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing) return
    target.useMediaCoordinateSpace(({ context }) => {
      context.font = `${FONT_SIZE}px ${CHART_FONT}`
      context.textBaseline = 'middle'
      for (let i = 0; i < drawing.lines.length; i++) {
        const y = this.pillY[i]!
        if (Number.isNaN(y)) continue
        const { label, tone } = drawing.lines[i]!
        const width = context.measureText(label).width + 10
        const x = Math.max(0, this.paneWidth - width - 4)
        context.fillStyle = colors.tone(tone)
        context.beginPath()
        context.roundRect(x, y - PILL_HEIGHT / 2, width, PILL_HEIGHT, PILL_HEIGHT / 2)
        context.fill()
        context.fillStyle = colors.background
        context.fillText(label, x + 5, y)
      }
    })
  }

  paneViews() {
    return this.views
  }

  autoscaleInfo(): null {
    return null
  }

  hitTest(_x: number, y: number) {
    const drawing = this.drawing
    if (!drawing) return null
    for (let i = 0; i < drawing.lines.length; i++) {
      if (Math.abs(y - this.lineY[i]!) <= HIT) {
        return {
          externalId: drawing.lines[i]!.id,
          zOrder: 'normal' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 1,
        }
      }
    }
    return null
  }
}
