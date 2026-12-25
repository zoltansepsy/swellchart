import type {
  AutoscaleInfo,
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { nearest, rectDistance, type TouchHit } from '@/features/chart/clickTarget'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { logicalToX } from '@/features/chart/logicalToX'
import type { PlanDrawing } from '@/features/plans/chart/drawing'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const HIT = 4
const PLATE_ALPHA = 0.85
const FONT_SIZE = 11

/** As WavePrimitive's: User Timing around `fn` when the perf story asks for it. */
function measured(name: string, fn: () => void) {
  if (!(globalThis as { __planPerf?: boolean }).__planPerf) {
    fn()
    return
  }
  const start = performance.now()
  fn()
  performance.measure(name, { start, end: performance.now() })
}

/**
 * The selected plan: entry, stop and liquidation lines, the entry zone and target bands. Coordinates
 * are computed in updateAllViews into preallocated arrays; drawing allocates nothing per frame but
 * the canvas's own calls.
 */
export class PlanPrimitive implements ISeriesPrimitive {
  private drawing: PlanDrawing | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private x1 = 0
  private x2 = 0
  private paneWidth = 0
  /** Scrolled out of view: nothing is drawn, so no label is left pinned to the pane's edge. */
  private offScreen = false
  private lineY = new Float64Array(0)
  private bandTop = new Float64Array(0)
  private bandBottom = new Float64Array(0)
  // A moving entry's path (at most one line has one) and its guide.
  private pathX = new Float64Array(0)
  private pathY = new Float64Array(0)
  private pathLine = -1
  private guideX = new Float64Array(0)
  private guideY = new Float64Array(0)

  private readonly timeToLogical: (time: number) => Logical | null

  constructor({ timeToLogical }: { timeToLogical: (time: number) => Logical | null }) {
    this.timeToLogical = timeToLogical
  }

  private readonly bandRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('plan:draw', () => this.drawBands(target)),
  }
  private readonly lineRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('plan:draw', () => this.drawLines(target)),
  }
  private readonly labelRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => measured('plan:draw', () => this.drawLabels(target)),
  }
  private readonly views = [
    { zOrder: () => 'bottom' as const, renderer: () => this.bandRenderer },
    { zOrder: () => 'normal' as const, renderer: () => this.lineRenderer },
    { zOrder: () => 'top' as const, renderer: () => this.labelRenderer },
  ]

  /** The same object is a no-op. */
  setDrawing(drawing: PlanDrawing | null) {
    if (drawing === this.drawing) return
    this.drawing = drawing
    this.lineY = new Float64Array(drawing?.lines.length ?? 0).fill(NaN)
    this.bandTop = new Float64Array(drawing?.bands.length ?? 0).fill(NaN)
    this.bandBottom = new Float64Array(drawing?.bands.length ?? 0).fill(NaN)
    this.pathLine = drawing?.lines.findIndex((l) => l.path?.length) ?? -1
    const points = drawing?.lines[this.pathLine]?.path?.length ?? 0
    this.pathX = new Float64Array(points).fill(NaN)
    this.pathY = new Float64Array(points).fill(NaN)
    this.guideX = new Float64Array(drawing?.guide?.length ?? 0).fill(NaN)
    this.guideY = new Float64Array(drawing?.guide?.length ?? 0).fill(NaN)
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
    measured('plan:updateAllViews', () => this.layout())
  }

  private layout() {
    const param = this.param
    const drawing = this.drawing
    if (!param || !drawing) return
    const time = param.chart.timeScale()
    this.paneWidth = time.width()
    const toX = (t: number) => {
      const logical = this.timeToLogical(t)
      return logical === null ? null : logicalToX(time, logical)
    }
    this.x1 = toX(drawing.from) ?? 0
    this.x2 = drawing.to === null ? this.paneWidth : (toX(drawing.to) ?? this.paneWidth)
    this.offScreen = this.x2 < 0 || this.x1 > this.paneWidth
    const y = (price: number) => param.series.priceToCoordinate(price) ?? NaN
    for (let i = 0; i < drawing.lines.length; i++) this.lineY[i] = y(drawing.lines[i]!.price)
    for (let i = 0; i < drawing.bands.length; i++) {
      this.bandTop[i] = y(drawing.bands[i]!.high)
      this.bandBottom[i] = y(drawing.bands[i]!.low)
    }
    const path = drawing.lines[this.pathLine]?.path
    for (let i = 0; i < this.pathX.length; i++) {
      this.pathX[i] = toX(path![i]!.time) ?? NaN
      this.pathY[i] = y(path![i]!.price)
    }
    for (let i = 0; i < this.guideX.length; i++) {
      this.guideX[i] = toX(drawing.guide![i]!.time) ?? NaN
      this.guideY[i] = y(drawing.guide![i]!.price)
    }
  }

  /** A line's height at `x`: its level, or for a path the height interpolated along it. */
  private heightAt(line: number, x: number): number {
    if (line !== this.pathLine) return this.lineY[line]!
    const { pathX, pathY } = this
    const last = pathX.length - 1
    for (let i = 1; i <= last; i++) {
      if (x < pathX[i]!) {
        const share = Math.max(0, (x - pathX[i - 1]!) / (pathX[i]! - pathX[i - 1]!))
        return pathY[i - 1]! + share * (pathY[i]! - pathY[i - 1]!)
      }
    }
    return pathY[last]!
  }

  private drawBands(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing || this.offScreen) return
    target.useBitmapCoordinateSpace(
      ({ context, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
        const left = Math.round(this.x1 * h)
        const width = Math.max(1, Math.round((this.x2 - this.x1) * h))
        const edge = Math.max(1, Math.round(v))
        for (let i = 0; i < drawing.bands.length; i++) {
          const top = Math.round(this.bandTop[i]! * v)
          const bottom = Math.round(this.bandBottom[i]! * v)
          if (Number.isNaN(top + bottom)) continue
          const band = drawing.bands[i]!
          context.fillStyle = colors.tone(band.tone, band.alpha)
          context.fillRect(left, top, width, Math.max(1, bottom - top))
          context.fillStyle = colors.tone(band.tone, 0.6)
          context.fillRect(left, top, width, edge)
          context.fillRect(left, bottom - edge, width, edge)
        }
      },
    )
  }

  private drawLines(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing || this.offScreen) return
    target.useBitmapCoordinateSpace(
      ({ context, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
        if (this.guideX.length > 0 && this.pathLine >= 0) {
          context.strokeStyle = colors.tone(drawing.lines[this.pathLine]!.tone, 0.7)
          context.lineWidth = Math.max(1, Math.round(v))
          context.setLineDash([3 * h, 3 * h])
          context.beginPath()
          for (let i = 0; i < this.guideX.length; i++) {
            const x = Math.round(this.guideX[i]! * h)
            const y = Math.round(this.guideY[i]! * v)
            if (i === 0) context.moveTo(x, y)
            else context.lineTo(x, y)
          }
          context.stroke()
        }
        for (let i = 0; i < drawing.lines.length; i++) {
          const y = this.lineY[i]!
          if (Number.isNaN(y)) continue
          const line = drawing.lines[i]!
          context.strokeStyle = colors.tone(line.tone)
          context.lineWidth = Math.max(1, Math.round(line.width * v))
          context.setLineDash(line.dash.map((d) => d * h))
          context.beginPath()
          if (i === this.pathLine) {
            for (let j = 0; j < this.pathX.length; j++) {
              const x = Math.round(this.pathX[j]! * h)
              const at = Math.round(this.pathY[j]! * v)
              if (j === 0) context.moveTo(x, at)
              else context.lineTo(x, at)
            }
            // The last level holds to the end of its bar, or of the drawing.
            const end = Math.round(this.pathY[this.pathY.length - 1]! * v)
            context.lineTo(Math.round(this.x2 * h), end)
          } else {
            context.moveTo(Math.round(this.x1 * h), Math.round(y * v))
            context.lineTo(Math.round(this.x2 * h), Math.round(y * v))
          }
          context.stroke()
        }
        context.setLineDash([])
      },
    )
  }

  private drawLabels(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing || this.offScreen) return
    target.useMediaCoordinateSpace(({ context }) => {
      context.font = `${FONT_SIZE}px ${CHART_FONT}`
      context.textBaseline = 'middle'
      // Kept inside the pane, also for a plan made at the newest bar.
      const labelX = (width: number) =>
        Math.max(0, Math.min(Math.max(this.x1, 0) + 6, this.paneWidth - width - 4))
      const write = (text: string, y: number, tone: PlanDrawing['lines'][number]['tone']) => {
        const width = context.measureText(text).width
        const x = labelX(width)
        // A plate of the chart background keeps candles from showing through the text.
        context.fillStyle = colors.background
        context.globalAlpha = PLATE_ALPHA
        context.fillRect(x - 2, y - 7, width + 4, 14)
        context.globalAlpha = 1
        context.fillStyle = colors.tone(tone)
        context.fillText(text, x, y)
      }
      for (let i = 0; i < drawing.lines.length; i++) {
        const { label, tone } = drawing.lines[i]!
        const x = i === this.pathLine ? labelX(context.measureText(label).width) : 0
        const y = this.heightAt(i, x)
        if (!Number.isNaN(y)) write(label, y - 8, tone)
      }
      for (let i = 0; i < drawing.bands.length; i++) {
        const { label, tone } = drawing.bands[i]!
        const top = this.bandTop[i]!
        const height = this.bandBottom[i]! - top
        if (!label || Number.isNaN(height)) continue
        write(label, height >= 14 ? top + height / 2 : top - 8, tone)
      }
    })
  }

  paneViews() {
    return this.views
  }

  autoscaleInfo(): AutoscaleInfo | null {
    const range = this.drawing?.autoscale
    return range ? { priceRange: { minValue: range.min, maxValue: range.max } } : null
  }

  /** The library passes no reach; a finger does, and gets the nearest shape and its distance. */
  hitTest(x: number, y: number, finger?: number) {
    if (finger !== undefined) return this.touchHit(x, y, finger)
    const drawing = this.drawing
    if (!drawing || x < this.x1 || x > this.x2) return null
    for (let i = 0; i < drawing.lines.length; i++) {
      if (Math.abs(y - this.heightAt(i, x)) <= HIT) {
        return {
          externalId: drawing.lines[i]!.id,
          zOrder: 'normal' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 1,
        }
      }
    }
    for (let i = 0; i < drawing.bands.length; i++) {
      const top = this.bandTop[i]!
      const bottom = this.bandBottom[i]!
      // A band thinner than the pointer's reach (a single-price target) still takes it.
      const slack = bottom - top < 2 * HIT ? HIT : 0
      if (y >= top - slack && y <= bottom + slack) {
        return {
          externalId: drawing.bands[i]!.id,
          zOrder: 'bottom' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 0,
        }
      }
    }
    return null
  }

  private touchHit(x: number, y: number, reach: number): TouchHit | null {
    const drawing = this.drawing
    if (!drawing || this.offScreen) return null
    const within = (id: string, line: boolean, distance: number): TouchHit | null =>
      distance <= reach
        ? {
            externalId: id,
            zOrder: line ? 'normal' : 'bottom',
            cursorStyle: 'pointer',
            hitTestPriority: line ? 1 : 0,
            distance,
          }
        : null
    // A sloped line's height where the finger is, or at its end.
    const at = Math.min(Math.max(x, this.x1), this.x2)
    return nearest([
      ...drawing.lines.map((line, i) => {
        const h = this.heightAt(i, at)
        return within(line.id, true, rectDistance(x, y, this.x1, h, this.x2, h))
      }),
      ...drawing.bands.map((band, i) =>
        within(
          band.id,
          false,
          rectDistance(x, y, this.x1, this.bandTop[i]!, this.x2, this.bandBottom[i]!),
        ),
      ),
    ])
  }
}
