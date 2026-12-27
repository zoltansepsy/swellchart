import type {
  ISeriesPrimitive,
  IPrimitivePaneRenderer,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
} from 'lightweight-charts'

import { nearest, type TouchHit } from '@/features/chart/clickTarget'
import type { ChartColors } from '@/features/chart/colors'
import { logicalToX } from '@/features/chart/logicalToX'
import type { CountDraw, LiveEnd, ScenarioDrawing } from '@/features/scenarios/chart/drawing'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

export interface WavePrimitiveOptions {
  /** Logical index of any time (ChartController.timeToLogical). */
  timeToLogical: (time: number) => Logical | null
}

const HIT = 4
const EMPTY: ScenarioDrawing = { counts: [], invalidation: null, zones: [], levels: [] }

/** A count's points in pane pixels (NaN where off the scales); index 0 is the start. */
interface Geometry {
  count: CountDraw
  xs: Float64Array
  ys: Float64Array
}

const SAME_END = (a: LiveEnd | undefined, b: LiveEnd | undefined) =>
  a === b || (a !== undefined && b !== undefined && a.time === b.time && a.price === b.price)

/**
 * The wave counts on the price pane (#21): a polyline per count. Their names, wave numbers and the
 * invalidation line are the label layout's; target bands are drawn by ZonePrimitive. Coordinates
 * are computed in updateAllViews (every pan and zoom); `draw` allocates nothing.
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
  private colors: ChartColors | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private geometry: Geometry[] = []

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
    }))
    this.param?.requestUpdate()
  }

  setLiveEnds(m: ReadonlyMap<string, LiveEnd>) {
    let same = m.size === this.ends.size
    if (same) for (const [id, end] of m) if (!SAME_END(end, this.ends.get(id))) same = false
    if (same) return
    this.ends = m
    this.param?.requestUpdate()
  }

  /** Where a count's wave in progress ends now, if that is beyond its stored end. */
  liveEnd(countId: string): LiveEnd | undefined {
    return this.ends.get(countId)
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

  // ---- coordinates -----------------------------------------------------------------------------

  updateAllViews() {
    measured('scenario:updateAllViews', () => this.layout())
  }

  private layout() {
    const param = this.param
    if (!param) return
    const time = param.chart.timeScale()
    const series = param.series
    const toX = (t: number) => {
      const logical = this.opts.timeToLogical(t)
      if (logical === null) return NaN
      return logicalToX(time, logical) ?? NaN
    }
    const toY = (p: number) => series.priceToCoordinate(p) ?? NaN

    for (const g of this.geometry) {
      const { count, xs, ys } = g
      xs[0] = toX(count.start.time)
      ys[0] = toY(count.start.price)
      for (let i = 0; i < count.points.length; i++) {
        const p = count.points[i]!
        const end = i === count.live ? this.ends.get(count.id) : undefined
        xs[i + 1] = toX(end ? end.time : p.time)
        ys[i + 1] = toY(end ? end.price : p.price)
      }
    }
  }

  // ---- drawing ---------------------------------------------------------------------------------

  private readonly linesRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) =>
      measured('scenario:draw', () => {
        const colors = this.colors
        if (!colors) return
        target.useBitmapCoordinateSpace(
          ({ context: c, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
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
          },
        )
      }),
  }

  /** A dot where the highlighted count starts. */
  private readonly topRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) =>
      measured('scenario:draw', () => {
        const colors = this.colors
        if (!colors) return
        target.useMediaCoordinateSpace(({ context: c }) => {
          for (const { count, xs, ys } of this.geometry) {
            if (!count.highlighted || Number.isNaN(xs[0]! + ys[0]!)) continue
            c.fillStyle = colors.tone(count.tone)
            c.beginPath()
            c.arc(xs[0]!, ys[0]!, 2, 0, Math.PI * 2)
            c.fill()
          }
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

  /** The library passes no reach; a finger does, and gets the nearest line and its distance. */
  hitTest(x: number, y: number, finger?: number): TouchHit | null {
    const reach = finger ?? HIT
    const hits: TouchHit[] = []
    // Back to front, so that of equals the one drawn last wins.
    for (let g = this.geometry.length - 1; g >= 0; g--) {
      const { count, xs, ys } = this.geometry[g]!
      for (let i = 1; i < xs.length; i++) {
        const distance = distanceToSegment(x, y, xs[i - 1]!, ys[i - 1]!, xs[i]!, ys[i]!)
        if (distance > reach) continue
        hits.push({
          externalId: `scn|${count.id}|line`,
          zOrder: 'normal',
          cursorStyle: 'pointer',
          hitTestPriority: 1,
          distance,
        })
      }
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
