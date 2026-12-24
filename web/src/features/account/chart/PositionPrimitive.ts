import type {
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { parsePositionHit, type PositionDrawing, type PositionLine } from './drawing'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

export const HIT = 4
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

/** Which labels stay when the pane has no room for all of them. */
const KEEP_FIRST: Record<PositionLine['kind'], number> = { entry: 0, liq: 1, stop: 2, tp: 3 }
/** The place in the stack of the pill that stands for the ones left out. */
const MORE = -1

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
  /** The same lines, the label to keep first ahead. */
  private byRank = new Int32Array(0)
  private kept = new Uint8Array(0)
  private stack = new Int32Array(0)
  /** How many labels have no room, and where the pill that says so is. */
  private hidden = 0
  private moreY = NaN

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
    // Within a kind, the one the price reaches first: the number in its id, on either side.
    const reached = lines.map((l) => parsePositionHit(l.id)?.n ?? 0)
    this.byRank = this.order
      .slice()
      .sort(
        (a, b) =>
          KEEP_FIRST[lines[a]!.kind] - KEEP_FIRST[lines[b]!.kind] || reached[a]! - reached[b]!,
      )
    this.kept = new Uint8Array(lines.length)
    this.stack = new Int32Array(lines.length + 1)
    this.hidden = 0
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
    this.stackPills(param.series.getPane().getHeight())
  }

  /**
   * Pills go down from their line so as not to overlap, then back up from the pane's bottom edge.
   * A line outside the pane has no label in it. Without room for all, the least important ones
   * make way for one "+N more".
   */
  private stackPills(height: number) {
    const inPane = (i: number) => this.lineY[i]! >= 0 && this.lineY[i]! <= height
    const room = Math.max(1, Math.floor((height - PILL_HEIGHT) / PILL_STEP) + 1)
    let count = 0
    for (let i = 0; i < this.lineY.length; i++) if (inPane(i)) count++
    let free = count > room ? room - 1 : count
    this.hidden = count - free
    this.kept.fill(0)
    for (let k = 0; k < this.byRank.length && free > 0; k++) {
      const i = this.byRank[k]!
      if (!inPane(i)) continue
      this.kept[i] = 1
      free--
    }

    let size = 0
    let more = this.hidden > 0
    for (let k = 0; k < this.order.length; k++) {
      const i = this.order[k]!
      this.pillY[i] = NaN
      if (!inPane(i)) continue
      if (this.kept[i]) this.stack[size++] = i
      else if (more) {
        this.moreY = this.lineY[i]!
        this.stack[size++] = MORE
        more = false
      }
    }

    const at = (i: number) => (i === MORE ? this.moreY : this.pillY[i]!)
    const put = (i: number, y: number) => {
      if (i === MORE) this.moreY = y
      else this.pillY[i] = y
    }
    let next = PILL_HEIGHT / 2
    for (let k = 0; k < size; k++) {
      const i = this.stack[k]!
      const y = Math.max(i === MORE ? this.moreY : this.lineY[i]!, next)
      put(i, y)
      next = y + PILL_STEP
    }
    let limit = height - PILL_HEIGHT / 2
    for (let k = size - 1; k >= 0; k--) {
      const i = this.stack[k]!
      const y = Math.min(at(i), limit)
      put(i, y)
      limit = y - PILL_STEP
    }
  }

  /** Where the pills are, for tests. */
  get pillPositions(): readonly number[] {
    return Array.from(this.pillY)
  }

  /** The "+N more" pill, for tests; null while every label has room. */
  get overflow(): { count: number; y: number } | null {
    return this.hidden === 0 ? null : { count: this.hidden, y: this.moreY }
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
      const pill = (text: string, tone: PositionLine['tone'], y: number) => {
        const width = context.measureText(text).width + 10
        const x = Math.max(0, this.paneWidth - width - 4)
        context.fillStyle = colors.tone(tone)
        context.beginPath()
        context.roundRect(x, y - PILL_HEIGHT / 2, width, PILL_HEIGHT, PILL_HEIGHT / 2)
        context.fill()
        context.fillStyle = colors.background
        context.fillText(text, x + 5, y)
      }
      for (let i = 0; i < drawing.lines.length; i++) {
        const y = this.pillY[i]!
        if (!Number.isNaN(y)) pill(drawing.lines[i]!.label, drawing.lines[i]!.tone, y)
      }
      if (this.hidden > 0) pill(`+${this.hidden} more`, 'muted', this.moreY)
    })
  }

  paneViews() {
    return this.views
  }

  autoscaleInfo(): null {
    return null
  }

  /** The nearest line within reach of `y`; a finger passes its own, and is told how far. */
  hitTest(_x: number, y: number, finger?: number) {
    const drawing = this.drawing
    if (!drawing) return null
    let found: string | null = null
    let best = finger ?? HIT
    for (let i = 0; i < drawing.lines.length; i++) {
      const off = Math.abs(y - this.lineY[i]!)
      if (off <= best && (found === null || off < best)) {
        found = drawing.lines[i]!.id
        best = off
      }
    }
    return found === null
      ? null
      : {
          externalId: found,
          zOrder: 'normal' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 1,
          ...(finger === undefined ? {} : { distance: best }),
        }
  }
}
