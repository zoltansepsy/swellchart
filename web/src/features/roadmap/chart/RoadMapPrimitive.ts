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
import type { ChartColors } from '@/features/chart/colors'
import { boxId, type RoadDrawing } from '@/features/roadmap/chart/drawing'
import { fillX } from '@/features/roadmap/chart/layout'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const MIN_HEIGHT = 4
/** How far from its near edge a hit still takes an open-ended box. */
const OPEN_REACH = 48
/** Where the path meets an open-ended zone, inside its near edge. */
const OPEN_DEPTH = 28
const ALPHA = { active: 0.16, ahead: 0.08, done: 0.05 }

interface Rect {
  number: number
  x1: number
  y1: number
  x2: number
  y2: number
  /** Which price side is open: no border is drawn there. */
  open: 'top' | 'bottom' | null
}

interface Point {
  x: number
  y: number
}

/**
 * A road map on the price pane: a box per stage and the path through them. Its names and the levels
 * that cancel it are the label layout's (`marks.ts`). Geometry is computed in updateAllViews;
 * drawing only reads it.
 */
export class RoadMapPrimitive implements ISeriesPrimitive {
  private drawing: RoadDrawing | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private boxes: Rect[] = []
  private past: Point[] = []
  private ahead: Point[] = []

  private readonly timeToLogical: (time: number) => Logical | null
  private readonly logicalToX: (logical: number) => number | null

  constructor({
    timeToLogical,
    logicalToX,
  }: {
    timeToLogical: (time: number) => Logical | null
    logicalToX: (logical: number) => number | null
  }) {
    this.timeToLogical = timeToLogical
    this.logicalToX = logicalToX
  }

  private readonly bandRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => this.drawBoxes(target),
  }
  private readonly lineRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => this.drawLines(target),
  }
  private readonly views = [
    { zOrder: () => 'bottom' as const, renderer: () => this.bandRenderer },
    { zOrder: () => 'normal' as const, renderer: () => this.lineRenderer },
  ]

  setDrawing(drawing: RoadDrawing | null) {
    if (drawing === this.drawing) return
    this.drawing = drawing
    if (!drawing) this.clear()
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

  private clear() {
    this.boxes = []
    this.past = []
    this.ahead = []
  }

  updateAllViews() {
    const param = this.param
    const drawing = this.drawing
    if (!param || !drawing) return
    this.clear()
    const width = param.chart.timeScale().width()
    const height = param.chart.paneSize(0).height
    const toX = (time: number) => {
      const logical = this.timeToLogical(time)
      return logical === null ? null : this.logicalToX(logical)
    }
    const toY = (price: number) => param.series.priceToCoordinate(price)

    for (const stage of drawing.stages) {
      const x1 = toX(stage.from)
      const x2 = stage.to === null ? width : toX(stage.to)
      let y1 = stage.high === null ? 0 : toY(stage.high)
      let y2 = stage.low === null ? height : toY(stage.low)
      if (x1 === null || x2 === null || y1 === null || y2 === null) continue
      const open = stage.high === null ? 'top' : stage.low === null ? 'bottom' : null
      if (open === null && y2 - y1 < MIN_HEIGHT) {
        const centre = (y1 + y2) / 2
        y1 = centre - MIN_HEIGHT / 2
        y2 = centre + MIN_HEIGHT / 2
      }
      // An open end stops at the pane's edge; the near edge can be beyond it.
      if (open === 'top') y1 = Math.min(0, y2 - MIN_HEIGHT)
      if (open === 'bottom') y2 = Math.max(height, y1 + MIN_HEIGHT)
      this.boxes.push({
        number: stage.number,
        x1,
        y1,
        x2: Math.max(x1 + MIN_HEIGHT, x2),
        y2,
        open,
      })
    }

    const point = ({ time, price }: { time: number; price: number }): Point | null => {
      const x = toX(time)
      const y = toY(price)
      return x === null || y === null ? null : { x, y }
    }
    const { past, now, ahead } = drawing.path
    const last = point(now)
    if (last) {
      this.past = [...past.map(point).filter((p) => p !== null), last]
      const known = ahead.map((a) => (a.time === null ? null : toX(a.time)))
      const xs = fillX(known, last.x, Math.max(width - 24, last.x + 40))
      this.ahead = [last]
      ahead.forEach((a, i) => {
        const box = this.boxes.find((b) => b.number === a.number)
        if (!box) return
        const y =
          box.open === 'top'
            ? box.y2 - OPEN_DEPTH
            : box.open === 'bottom'
              ? box.y1 + OPEN_DEPTH
              : (box.y1 + box.y2) / 2
        this.ahead.push({ x: xs[i]!, y })
      })
    }
  }

  private drawBoxes(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing) return
    target.useBitmapCoordinateSpace(
      ({ context, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
        const edge = Math.max(1, Math.round(v))
        for (const box of this.boxes) {
          const stage = drawing.stages[box.number - 1]!
          const tone = stage.direction === 'up' ? 'bull' : 'bear'
          const left = Math.round(box.x1 * h)
          const width = Math.max(1, Math.round((box.x2 - box.x1) * h))
          const top = Math.round(box.y1 * v)
          const bottom = Math.round(box.y2 * v)
          context.fillStyle = colors.tone(tone, ALPHA[stage.state])
          context.fillRect(left, top, width, bottom - top)
          context.fillStyle = colors.tone(tone, stage.state === 'active' ? 0.6 : 0.35)
          if (box.open !== 'top') context.fillRect(left, top, width, edge)
          if (box.open !== 'bottom') context.fillRect(left, bottom - edge, width, edge)
          context.fillRect(left, top, edge, bottom - top)
          // No right border where the box runs to the pane's edge.
          if (stage.to !== null) context.fillRect(left + width - edge, top, edge, bottom - top)
        }
      },
    )
  }

  private drawLines(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing) return
    target.useBitmapCoordinateSpace(
      ({ context, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
        const path = (points: readonly Point[]) => {
          context.beginPath()
          points.forEach((p, i) => {
            if (i === 0) context.moveTo(Math.round(p.x * h), Math.round(p.y * v))
            else context.lineTo(Math.round(p.x * h), Math.round(p.y * v))
          })
          context.stroke()
        }
        context.lineWidth = Math.max(1, Math.round(1.5 * v))
        context.setLineDash([])
        context.strokeStyle = colors.tone('muted')
        path(this.past)
        context.setLineDash([5 * h, 4 * h])
        context.strokeStyle = colors.tone('accent')
        path(this.ahead)
        context.setLineDash([])
      },
    )
  }

  paneViews() {
    return this.views
  }

  autoscaleInfo(): AutoscaleInfo | null {
    const range = this.drawing?.autoscale
    return range ? { priceRange: { minValue: range.min, maxValue: range.max } } : null
  }

  /** What of a box can be hit: all of it, or only the near edge's side of an open-ended one. */
  private reachable(box: Rect) {
    if (box.open === 'top') return { y1: Math.max(box.y1, box.y2 - OPEN_REACH), y2: box.y2 }
    if (box.open === 'bottom') return { y1: box.y1, y2: Math.min(box.y2, box.y1 + OPEN_REACH) }
    return { y1: box.y1, y2: box.y2 }
  }

  hitTest(x: number, y: number, finger?: number): TouchHit | null {
    const drawing = this.drawing
    if (!drawing) return null
    const reach = finger ?? 0
    const found = (
      externalId: string,
      r: { x1: number; y1: number; x2: number; y2: number },
    ): TouchHit | null => {
      const distance = rectDistance(x, y, r.x1, r.y1, r.x2, r.y2)
      return distance <= reach
        ? {
            externalId,
            zOrder: 'bottom',
            cursorStyle: 'pointer',
            hitTestPriority: 0,
            distance,
          }
        : null
    }
    return nearest(
      this.boxes.map((box) =>
        found(boxId(drawing.id, box.number), { ...box, ...this.reachable(box) }),
      ),
    )
  }
}
