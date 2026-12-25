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
import { boxId, pillId, type RoadDrawing } from '@/features/roadmap/chart/drawing'
import { fillX, placeLabels, type PlacedLabel } from '@/features/roadmap/chart/layout'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

const FONT_SIZE = 11
/** The chart's font is monospaced: a label's width follows from its length. */
const CHAR = FONT_SIZE * 0.6
const LINE = 13
const PLATE_ALPHA = 0.85
/** A pane narrower than this writes short prices. */
const NARROW = 480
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

interface Pill extends Rect {
  text: string
}

/**
 * A road map on the price pane: a box per stage, the path through them, the levels that cancel it
 * and a pill pointing to the active zone when it is out of view. Geometry is computed in
 * updateAllViews; drawing only reads it.
 */
export class RoadMapPrimitive implements ISeriesPrimitive {
  private drawing: RoadDrawing | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private paneWidth = 0
  private boxes: Rect[] = []
  private past: Point[] = []
  private ahead: Point[] = []
  private lines: { y: number; label: string }[] = []
  private lineStart = 0
  private labels: PlacedLabel[] = []
  private pill: Pill | null = null

  /** Null without a canvas (jsdom): widths are then estimated. */
  private measurer: CanvasRenderingContext2D | null | undefined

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
  private readonly labelRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => this.drawLabels(target),
  }
  private readonly views = [
    { zOrder: () => 'bottom' as const, renderer: () => this.bandRenderer },
    { zOrder: () => 'normal' as const, renderer: () => this.lineRenderer },
    { zOrder: () => 'top' as const, renderer: () => this.labelRenderer },
  ]

  /** Measured when placed, not when drawn: the plate and the hit box are right from the start. */
  private textWidth(text: string): number {
    if (this.measurer === undefined) {
      this.measurer =
        typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d')
    }
    if (!this.measurer) return text.length * CHAR
    this.measurer.font = `${FONT_SIZE}px ${CHART_FONT}`
    return this.measurer.measureText(text).width
  }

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
    this.lines = []
    this.labels = []
    this.pill = null
  }

  updateAllViews() {
    const param = this.param
    const drawing = this.drawing
    if (!param || !drawing) return
    this.clear()
    const width = (this.paneWidth = param.chart.timeScale().width())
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
      this.lineStart = last.x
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
      for (const cancel of drawing.cancels) {
        const y = toY(cancel.price)
        if (y !== null) this.lines.push({ y, label: cancel.label })
      }
    }
    this.layoutLabels(drawing, width, height)
  }

  private layoutLabels(drawing: RoadDrawing, width: number, height: number) {
    const narrow = width < NARROW
    const text = (number: number) => {
      const stage = drawing.stages[number - 1]!
      return narrow ? stage.short : stage.label
    }
    const active = drawing.stages.find((s) => s.state === 'active')
    const box = this.boxes.find((b) => b.number === active?.number)
    if (active && box) {
      const above = box.y2 < 0
      const below = box.y1 > height
      const right = box.x1 > width
      if (above || below || right) {
        const arrow = above ? '▲' : below ? '▼' : '▶'
        const words = `${arrow} ${active.number} · ${text(active.number).split(' ').slice(2).join(' ')}`
        const w = this.textWidth(words) + 12
        const y = above ? 8 : below ? height - 28 : Math.min(Math.max(box.y1, 8), height - 28)
        const x = width - w - 8
        this.pill = {
          number: active.number,
          x1: x,
          y1: y,
          x2: x + w,
          y2: y + 20,
          open: null,
          text: words,
        }
      }
    }
    this.labels = placeLabels(
      this.boxes.map((b) => {
        const stage = drawing.stages[b.number - 1]!
        const lines = stage.window ? [text(b.number), stage.window] : [text(b.number)]
        return {
          number: b.number,
          active: stage.state === 'active',
          box: b,
          width: Math.max(...lines.map((l) => this.textWidth(l))) + 6,
          height: lines.length * LINE + 2,
        }
      }),
      { width, height },
    )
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
        context.strokeStyle = colors.tone('invalidation')
        context.lineWidth = Math.max(1, Math.round(v))
        for (const line of this.lines) {
          path([
            { x: this.lineStart, y: line.y },
            { x: this.paneWidth, y: line.y },
          ])
        }
        context.setLineDash([])
      },
    )
  }

  private drawLabels(target: DrawTarget) {
    const { colors, drawing } = this
    if (!colors || !drawing) return
    target.useMediaCoordinateSpace(({ context }) => {
      context.font = `${FONT_SIZE}px ${CHART_FONT}`
      context.textBaseline = 'middle'
      const plate = (x: number, y: number, width: number, height: number) => {
        context.fillStyle = colors.background
        context.globalAlpha = PLATE_ALPHA
        context.fillRect(x, y, width, height)
        context.globalAlpha = 1
      }
      for (const label of this.labels) {
        const stage = drawing.stages[label.number - 1]!
        plate(label.x, label.y, label.width, label.height)
        context.fillStyle = colors.tone(stage.direction === 'up' ? 'bull' : 'bear')
        if (label.compact) {
          context.fillText(String(label.number), label.x + 5, label.y + label.height / 2)
          continue
        }
        const words = this.paneWidth < NARROW ? stage.short : stage.label
        context.fillText(words, label.x + 3, label.y + 1 + LINE / 2)
        if (stage.window) {
          context.fillStyle = colors.tone('muted')
          context.fillText(stage.window, label.x + 3, label.y + 1 + LINE * 1.5)
        }
      }
      context.fillStyle = colors.tone('invalidation')
      for (const line of this.lines) {
        const width = context.measureText(line.label).width
        context.fillText(line.label, this.paneWidth - width - 6, line.y - 8)
      }
      const pill = this.pill
      if (pill) {
        plate(pill.x1, pill.y1, pill.x2 - pill.x1, pill.y2 - pill.y1)
        context.strokeStyle = colors.tone('accent')
        context.lineWidth = 1
        context.strokeRect(
          pill.x1 + 0.5,
          pill.y1 + 0.5,
          pill.x2 - pill.x1 - 1,
          pill.y2 - pill.y1 - 1,
        )
        context.fillStyle = colors.tone('accent')
        context.fillText(pill.text, pill.x1 + 6, (pill.y1 + pill.y2) / 2)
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
      top: boolean,
      r: { x1: number; y1: number; x2: number; y2: number },
    ): TouchHit | null => {
      const distance = rectDistance(x, y, r.x1, r.y1, r.x2, r.y2)
      return distance <= reach
        ? {
            externalId,
            zOrder: top ? 'top' : 'bottom',
            cursorStyle: 'pointer',
            hitTestPriority: top ? 1 : 0,
            distance,
          }
        : null
    }
    return nearest([
      this.pill && found(pillId(drawing.id), true, this.pill),
      ...this.boxes.map((box) =>
        found(boxId(drawing.id, box.number), false, { ...box, ...this.reachable(box) }),
      ),
    ])
  }
}
