import type {
  ISeriesPrimitive,
  IPrimitivePaneRenderer,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { nearest, rectDistance, type TouchHit } from '@/features/chart/clickTarget'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { onFontsLoaded } from '@/features/chart/fonts'
import { logicalToX } from '@/features/chart/logicalToX'
import type { CountDraw, LiveEnd, ScenarioDrawing } from '@/features/scenarios/chart/drawing'
import { pctFrom } from '@/features/scenarios/format'
import { formatPct } from '@/lib/format'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

export interface WavePrimitiveOptions {
  /** Logical index of any time (ChartController.timeToLogical). */
  timeToLogical: (time: number) => Logical | null
}

const PILL_HEIGHT = 18
const PILL_PAD = 6
const PILL_GAP = 6
const HIT = 4
const EMPTY: ScenarioDrawing = { counts: [], invalidation: null, zones: [], tags: [] }

interface Pill {
  id: string
  label: string
  x: number
  y: number
  w: number
  hollow: boolean
}

/** A count's points in pane pixels (NaN where off the scales); index 0 is the start. */
interface Geometry {
  count: CountDraw
  xs: Float64Array
  ys: Float64Array
  pills: Pill[]
}

const SAME_END = (a: LiveEnd | undefined, b: LiveEnd | undefined) =>
  a === b || (a !== undefined && b !== undefined && a.time === b.time && a.price === b.price)

/**
 * The wave counts on the price pane (#21): a polyline per count, pills on the highlighted one, a
 * dashed invalidation line with its % tag. Target bands are drawn by ZonePrimitive. Coordinates are
 * computed in updateAllViews (every pan and zoom); `draw` allocates nothing.
 */
/**
 * Times `fn` as a User Timing measure when `window.__scenarioPerf` is set (the perf story does),
 * so a run can separate the overlay's own cost from frame noise. Off, it is one property read.
 */
function measured(name: string, fn: () => void) {
  if (!(globalThis as { __scenarioPerf?: boolean }).__scenarioPerf) {
    fn()
    return
  }
  const start = performance.now()
  fn()
  performance.measure(name, { start, end: performance.now() })
}

export class WavePrimitive implements ISeriesPrimitive {
  private drawing: ScenarioDrawing = EMPTY
  private ends: ReadonlyMap<string, LiveEnd> = new Map()
  private reference: number | null = null
  private pctText: string | null = null
  private colors: ChartColors | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private geometry: Geometry[] = []
  private invY = NaN
  private invX = NaN
  private paneWidth = 0
  private readonly widths = new Map<string, number>()
  private measurer: CanvasRenderingContext2D | null | undefined
  private stopFonts: (() => void) | undefined

  private readonly opts: WavePrimitiveOptions

  constructor(opts: WavePrimitiveOptions) {
    this.opts = opts
  }

  // ---- data ------------------------------------------------------------------------------------

  setDrawing(d: ScenarioDrawing) {
    if (d === this.drawing) return
    this.drawing = d
    this.geometry = d.counts.map((count) => ({
      count,
      xs: new Float64Array(count.points.length + 1),
      ys: new Float64Array(count.points.length + 1),
      pills: [],
    }))
    this.recomputePct()
    this.param?.requestUpdate()
  }

  setLiveEnds(m: ReadonlyMap<string, LiveEnd>) {
    let same = m.size === this.ends.size
    if (same) for (const [id, end] of m) if (!SAME_END(end, this.ends.get(id))) same = false
    if (same) return
    this.ends = m
    this.param?.requestUpdate()
  }

  /** The price the invalidation distance is measured from (the last close). */
  setReference(price: number | null) {
    this.reference = price
    if (this.recomputePct()) this.param?.requestUpdate()
  }

  private recomputePct(): boolean {
    const inv = this.drawing.invalidation
    const text =
      inv && this.reference !== null && this.reference !== 0
        ? formatPct(pctFrom(inv.price, this.reference))
        : null
    if (text === this.pctText) return false
    this.pctText = text
    return true
  }

  applyColors(colors: ChartColors) {
    this.colors = colors
    this.widths.clear()
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>) {
    this.param = param
    this.stopFonts = onFontsLoaded(() => {
      this.widths.clear()
      this.param?.requestUpdate()
    })
  }

  detached() {
    this.stopFonts?.()
    this.param = null
    for (const g of this.geometry) g.pills = []
  }

  // ---- coordinates -----------------------------------------------------------------------------

  private textWidth(label: string): number {
    const known = this.widths.get(label)
    if (known !== undefined) return known
    if (this.measurer === undefined) {
      this.measurer =
        typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d')
    }
    let w = label.length * 7.5
    if (this.measurer) {
      this.measurer.font = `12px ${CHART_FONT}`
      w = this.measurer.measureText(label).width
    }
    this.widths.set(label, w)
    return w
  }

  updateAllViews() {
    measured('scenario:updateAllViews', () => this.layout())
  }

  private layout() {
    const param = this.param
    if (!param) return
    const time = param.chart.timeScale()
    const series = param.series
    this.paneWidth = time.width()
    const toX = (t: number) => {
      const logical = this.opts.timeToLogical(t)
      if (logical === null) return NaN
      return logicalToX(time, logical) ?? NaN
    }
    const toY = (p: number) => series.priceToCoordinate(p) ?? NaN

    for (const g of this.geometry) {
      const { count, xs, ys } = g
      const last = count.points.length - 1
      xs[0] = toX(count.start.time)
      ys[0] = toY(count.start.price)
      for (let i = 0; i <= last; i++) {
        const p = count.points[i]!
        const end = i === count.live ? this.ends.get(count.id) : undefined
        xs[i + 1] = toX(end ? end.time : p.time)
        ys[i + 1] = toY(end ? end.price : p.price)
      }
      g.pills.length = 0
      if (!count.highlighted) continue
      // De-clutter from the newest pill backwards: a pill that overlaps one already placed is
      // left out, the newest always stays.
      for (let i = last; i >= 0; i--) {
        const x = xs[i + 1]!
        const y = ys[i + 1]!
        if (Number.isNaN(x) || Number.isNaN(y)) continue
        const p = count.points[i]!
        const w = this.textWidth(p.label) + PILL_PAD * 2
        const top = p.side === 'above' ? y - PILL_GAP - PILL_HEIGHT : y + PILL_GAP
        const left = x - w / 2
        let clash = false
        for (const q of g.pills) {
          if (
            left < q.x + q.w &&
            left + w > q.x &&
            top < q.y + PILL_HEIGHT &&
            top + PILL_HEIGHT > q.y
          ) {
            clash = true
            break
          }
        }
        if (!clash) g.pills.push({ id: p.id, label: p.label, x: left, y: top, w, hollow: p.hollow })
      }
    }

    const inv = this.drawing.invalidation
    this.invY = inv ? toY(inv.price) : NaN
    this.invX = inv ? toX(inv.from) : NaN
  }

  // ---- drawing ---------------------------------------------------------------------------------

  private readonly linesRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) =>
      measured('scenario:draw', () => {
        const colors = this.colors
        if (!colors) return
        target.useBitmapCoordinateSpace(
          ({ context: c, horizontalPixelRatio: h, verticalPixelRatio: v, bitmapSize }) => {
            c.lineJoin = 'round'
            for (const g of this.geometry) {
              const { count, xs, ys } = g
              const n = xs.length
              if (!count.highlighted) {
                c.strokeStyle = colors.tone(count.tone, 0.35)
                c.fillStyle = colors.tone(count.tone, 0.35)
                c.lineWidth = Math.max(1, h)
                c.beginPath()
                let pen = false
                for (let i = 0; i < n; i++) {
                  const x = xs[i]!
                  const y = ys[i]!
                  if (Number.isNaN(x) || Number.isNaN(y)) {
                    pen = false
                    continue
                  }
                  if (pen) c.lineTo(x * h, y * v)
                  else c.moveTo(x * h, y * v)
                  pen = true
                }
                c.stroke()
                for (let i = 1; i < n; i++) {
                  const x = xs[i]!
                  const y = ys[i]!
                  if (Number.isNaN(x) || Number.isNaN(y)) continue
                  c.beginPath()
                  c.arc(x * h, y * v, 1.5 * h, 0, Math.PI * 2)
                  c.fill()
                }
                continue
              }
              c.strokeStyle = colors.tone(count.tone)
              c.lineWidth = Math.max(1, 2 * h)
              const live = count.live === null ? n : count.live + 1 // segment `live` ends at point live+1
              c.beginPath()
              let pen = false
              for (let i = 0; i < Math.min(n, live); i++) {
                const x = xs[i]!
                const y = ys[i]!
                if (Number.isNaN(x) || Number.isNaN(y)) {
                  pen = false
                  continue
                }
                if (pen) c.lineTo(x * h, y * v)
                else c.moveTo(x * h, y * v)
                pen = true
              }
              c.stroke()
              if (count.live !== null) {
                const x0 = xs[count.live]!
                const y0 = ys[count.live]!
                const x1 = xs[count.live + 1]!
                const y1 = ys[count.live + 1]!
                if (!Number.isNaN(x0 + y0 + x1 + y1)) {
                  c.setLineDash([4 * h, 3 * h])
                  c.beginPath()
                  c.moveTo(x0 * h, y0 * v)
                  c.lineTo(x1 * h, y1 * v)
                  c.stroke()
                  c.setLineDash([])
                }
              }
            }
            if (Number.isNaN(this.invY)) return
            c.strokeStyle = colors.tone('invalidation')
            c.lineWidth = Math.max(1, 1.5 * h)
            c.setLineDash([6 * h, 4 * h])
            c.beginPath()
            const from = Number.isNaN(this.invX) ? 0 : Math.max(0, this.invX * h)
            c.moveTo(from, this.invY * v)
            c.lineTo(bitmapSize.width, this.invY * v)
            c.stroke()
            c.setLineDash([])
          },
        )
      }),
  }

  private readonly topRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) =>
      measured('scenario:draw', () => {
        const colors = this.colors
        if (!colors) return
        target.useMediaCoordinateSpace(({ context: c, mediaSize }) => {
          c.textBaseline = 'middle'
          c.textAlign = 'center'
          for (const g of this.geometry) {
            const { count, xs, ys } = g
            const last = xs.length - 1
            if (!count.highlighted) {
              if (count.rank === null || Number.isNaN(xs[last]! + ys[last]!)) continue
              c.font = `11px ${CHART_FONT}`
              c.textAlign = 'left'
              // Full tone with a background halo: the digit is the ghost's only non-colour cue and
              // must pass text contrast; only its line is faded.
              const digit = String(count.rank)
              c.lineJoin = 'round'
              c.lineWidth = 3
              c.strokeStyle = colors.background
              c.strokeText(digit, xs[last]! + 6, ys[last]!)
              c.fillStyle = colors.tone(count.tone)
              c.fillText(digit, xs[last]! + 6, ys[last]!)
              c.textAlign = 'center'
              continue
            }
            if (!Number.isNaN(xs[0]! + ys[0]!)) {
              c.fillStyle = colors.tone(count.tone)
              c.beginPath()
              c.arc(xs[0]!, ys[0]!, 2, 0, Math.PI * 2)
              c.fill()
            }
            c.font = `12px ${CHART_FONT}`
            const tone = colors.tone(count.tone)
            for (const pill of g.pills) {
              c.beginPath()
              c.roundRect(pill.x, pill.y, pill.w, PILL_HEIGHT, PILL_HEIGHT / 2)
              if (pill.hollow) {
                c.fillStyle = colors.background
                c.fill()
                c.strokeStyle = tone
                c.lineWidth = 1.5
                c.stroke()
                c.fillStyle = tone
              } else {
                c.fillStyle = tone
                c.fill()
                c.fillStyle = colors.background
              }
              c.fillText(pill.label, pill.x + pill.w / 2, pill.y + PILL_HEIGHT / 2 + 0.5)
            }
          }
          const text = this.pctText
          // The distance is in the legend too: it gives way to a wave label standing there.
          const covered = (left: number) =>
            this.geometry.some((g) =>
              g.pills.some(
                (p) =>
                  p.x + p.w > left && p.y < this.invY - 2 && p.y + PILL_HEIGHT > this.invY - 17,
              ),
            )
          c.font = `11px ${CHART_FONT}`
          const w = text ? c.measureText(text).width + 8 : 0
          const x = mediaSize.width - 6
          if (text && !Number.isNaN(this.invY) && !covered(x - w)) {
            c.fillStyle = colors.background
            c.globalAlpha = 0.85
            c.fillRect(x - w, this.invY - 17, w, 15)
            c.globalAlpha = 1
            c.textAlign = 'right'
            c.fillStyle = colors.tone('invalidation')
            c.fillText(text, x - 4, this.invY - 9.5)
          }
          c.textAlign = 'start'
        })
      }),
  }

  private readonly lines = { zOrder: () => 'normal' as const, renderer: () => this.linesRenderer }
  private readonly top = { zOrder: () => 'top' as const, renderer: () => this.topRenderer }
  private readonly views = [this.lines, this.top]

  paneViews() {
    return this.views
  }

  // ---- hit testing -----------------------------------------------------------------------------

  /** The library passes no reach; a finger does, and gets the nearest shape and its distance. */
  hitTest(x: number, y: number, finger?: number) {
    if (finger !== undefined) return this.touchHit(x, y, finger)
    for (let g = this.geometry.length - 1; g >= 0; g--) {
      for (const pill of this.geometry[g]!.pills) {
        if (x >= pill.x && x <= pill.x + pill.w && y >= pill.y && y <= pill.y + PILL_HEIGHT) {
          return {
            externalId: pill.id,
            zOrder: 'top' as const,
            cursorStyle: 'pointer',
            hitTestPriority: 2,
          }
        }
      }
    }
    // A wave end whose pill was left out for room still answers with its label.
    const hidden = this.hiddenEnds().findLast((e) => Math.hypot(x - e.x, y - e.y) <= HIT * 2)
    if (hidden) {
      return {
        externalId: hidden.id,
        zOrder: 'top' as const,
        cursorStyle: 'pointer',
        hitTestPriority: 2,
      }
    }
    const inv = this.drawing.invalidation
    if (inv && !Number.isNaN(this.invY) && Math.abs(y - this.invY) <= HIT) {
      const left = Number.isNaN(this.invX) ? 0 : this.invX
      if (x >= left && x <= this.paneWidth) {
        return {
          externalId: inv.id,
          zOrder: 'normal' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 1,
        }
      }
    }
    for (let g = this.geometry.length - 1; g >= 0; g--) {
      const { count, xs, ys } = this.geometry[g]!
      for (let i = 1; i < xs.length; i++) {
        if (distanceToSegment(x, y, xs[i - 1]!, ys[i - 1]!, xs[i]!, ys[i]!) <= HIT) {
          return {
            externalId: `scn|${count.id}|line`,
            zOrder: 'normal' as const,
            cursorStyle: 'pointer',
            hitTestPriority: 1,
          }
        }
      }
    }
    return null
  }

  /** The highlighted count's wave ends that have no pill. */
  private hiddenEnds(): { id: string; x: number; y: number }[] {
    return this.geometry.flatMap(({ count, pills, xs, ys }) =>
      count.highlighted
        ? count.points.flatMap((p, i) =>
            pills.some((q) => q.id === p.id) ? [] : [{ id: p.id, x: xs[i + 1]!, y: ys[i + 1]! }],
          )
        : [],
    )
  }

  private touchHit(x: number, y: number, reach: number): TouchHit | null {
    const hits: TouchHit[] = []
    const add = (id: string, pill: boolean, distance: number) => {
      if (distance > reach) return
      hits.push({
        externalId: id,
        zOrder: pill ? 'top' : 'normal',
        cursorStyle: 'pointer',
        hitTestPriority: pill ? 2 : 1,
        distance,
      })
    }
    // Back to front, so that of equals the one drawn last wins, as under a mouse.
    for (let g = this.geometry.length - 1; g >= 0; g--) {
      const { count, pills, xs, ys } = this.geometry[g]!
      for (const p of pills) {
        add(p.id, true, rectDistance(x, y, p.x, p.y, p.x + p.w, p.y + PILL_HEIGHT))
      }
      for (let i = 1; i < xs.length; i++) {
        const off = distanceToSegment(x, y, xs[i - 1]!, ys[i - 1]!, xs[i]!, ys[i]!)
        add(`scn|${count.id}|line`, false, off)
      }
    }
    // A finger right on such an end means it, not the line that runs through it.
    for (const e of this.hiddenEnds()) {
      const off = Math.hypot(x - e.x, y - e.y)
      add(e.id, true, off <= HIT * 2 ? 0 : off)
    }
    const inv = this.drawing.invalidation
    if (inv && !Number.isNaN(this.invY)) {
      const left = Number.isNaN(this.invX) ? 0 : this.invX
      add(inv.id, false, rectDistance(x, y, left, this.invY, this.paneWidth, this.invY))
    }
    return nearest(hits)
  }
}

/** Distance from (px, py) to the segment; Infinity when an end is off the scales. */
export function distanceToSegment(
  px: number,
  py: number,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): number {
  if (Number.isNaN(x1 + y1 + x2 + y2)) return Infinity
  const dx = x2 - x1
  const dy = y2 - y1
  const len2 = dx * dx + dy * dy
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / len2))
  return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy))
}
