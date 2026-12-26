import type {
  IChartApi,
  IPrimitivePaneRenderer,
  ISeriesPrimitive,
  Logical,
  SeriesAttachedParameter,
  SeriesType,
  Time,
  UTCTimestamp,
} from 'lightweight-charts'

import { currentBarSpacing } from '@/features/chart/barSpacing'
import { nearest, rectDistance, type TouchHit } from '@/features/chart/clickTarget'
import type { ChartColors } from '@/features/chart/colors'
import { logicalToX } from '@/features/chart/logicalToX'
import type { Band } from '@/features/gaps/chart/model'
import { ViewKey } from '@/features/gaps/chart/viewKey'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

export interface BandLook {
  tone: 'gap-cme' | 'gap-fvg'
  fillAlpha: number
  /** Bands are hidden below this bar spacing (zoomed far out). */
  minBarSpacing: number
  /** Names are left out below this bar spacing (`spots.ts`). */
  labelMinBarSpacing: number
}

export const CME_LOOK: BandLook = {
  tone: 'gap-cme',
  fillAlpha: 0.14,
  minBarSpacing: 0,
  labelMinBarSpacing: 0,
}
export const FVG_LOOK: BandLook = {
  tone: 'gap-fvg',
  fillAlpha: 0.08,
  minBarSpacing: 3,
  labelMinBarSpacing: 8,
}

export const FADE_MS = 600
const OPACITY = { open: 1, minor: 0.6, filled: 0.35 } as const

interface Rect {
  band: Band
  x1: number
  x2: number
  /** The smaller y (screen top) and the larger. */
  top: number
  bottom: number
  /** 0: not fading; else the time the fade started (ms). */
  fadeStart: number
}

/** The colour strings of one band style, built once per colour change, not per frame. */
interface Palette {
  fill: string
  part: string
  near: string
  target: string
}

const STYLES = ['open', 'minor', 'filled'] as const

function sameBands(a: readonly Band[], b: readonly Band[]): boolean {
  if (a === b) return true
  if (a.length !== b.length) return false
  for (let i = 0; i < a.length; i++) {
    const p = a[i]!
    const q = b[i]!
    if (
      p.id !== q.id ||
      p.from !== q.from ||
      p.to !== q.to ||
      p.low !== q.low ||
      p.high !== q.high ||
      p.target !== q.target ||
      p.fillPct !== q.fillPct ||
      p.status !== q.status ||
      p.style !== q.style ||
      p.direction !== q.direction
    ) {
      return false
    }
  }
  return true
}

function reducedMotion(): boolean {
  return typeof matchMedia === 'function' && matchMedia('(prefers-reduced-motion: reduce)').matches
}

/**
 * Gap and FVG bands: a translucent price band from the bar a gap formed in, running right until it
 * is filled, a faded look once filled, and an outline for the selected one. Fills and edges draw at
 * 'bottom' (under the candles), the outline at 'top'; the names are the label layout's. Coordinates
 * are computed in updateAllViews; nothing is allocated per frame after warm-up.
 */
export class GapBandPrimitive implements ISeriesPrimitive<Time> {
  private bands: readonly Band[] = []
  private selected: string | null = null
  private selectedBand: Band | null = null
  private colors: ChartColors | null = null
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private rects: Rect[] = []
  private rectCount = 0
  private readonly fades = new Map<string, number>()
  private readonly colorCache = new Map<string, string>()
  private palettes: Palette[] = []
  /** Rect indices by style, rebuilt each updateAllViews; rects that are fading are drawn singly. */
  private readonly byStyle: number[][] = [[], [], []]
  private readonly fading: number[] = []
  private frame = 0
  private readonly viewKey = new ViewKey()

  private readonly look: BandLook
  /** Logical index of any time, including times before the first loaded bar (ChartController.timeToLogical). */
  private readonly timeToLogical: ((time: number) => Logical | null) | undefined

  constructor(look: BandLook, timeToLogical?: (time: number) => Logical | null) {
    this.look = look
    this.timeToLogical = timeToLogical
  }

  /** Redraws only when the bands changed (by value). */
  setBands(bands: readonly Band[]): void {
    if (sameBands(this.bands, bands)) return
    const motion = !reducedMotion()
    if (motion) {
      const before = new Map(this.bands.map((b) => [b.id, b.status]))
      const now = typeof performance !== 'undefined' ? performance.now() : Date.now()
      for (const b of bands) {
        const was = before.get(b.id)
        if (was !== undefined && was !== 'filled' && b.status === 'filled')
          this.fades.set(b.id, now)
      }
    }
    this.bands = bands
    this.selectedBand = this.findSelected()
    this.viewKey.reset()
    this.param?.requestUpdate()
  }

  setSelected(id: string | null): void {
    if (id === this.selected) return
    this.selected = id
    this.selectedBand = this.findSelected()
    this.viewKey.reset()
    this.param?.requestUpdate()
  }

  applyColors(colors: ChartColors): void {
    this.colors = colors
    this.colorCache.clear()
    const a = this.look.fillAlpha
    this.palettes = STYLES.map((style) => {
      const o = OPACITY[style]
      return {
        fill: colors.tone(this.look.tone, a * o),
        part: colors.tone(this.look.tone, a * 0.4 * o),
        near: colors.tone(this.look.tone, 0.4 * o),
        target: colors.tone(this.look.tone, o),
      }
    })
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>): void {
    this.param = param
    this.viewKey.reset()
  }

  detached(): void {
    this.param = null
    this.viewKey.reset()
    this.rects = []
    this.rectCount = 0
    this.fades.clear()
    if (this.frame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(this.frame)
    this.frame = 0
  }

  private findSelected(): Band | null {
    if (this.selected === null) return null
    return this.bands.find((b) => b.id === this.selected) ?? null
  }

  private color(alpha: number): string {
    const key = alpha.toFixed(3)
    let c = this.colorCache.get(key)
    if (c === undefined) {
      c = this.colors ? this.colors.tone(this.look.tone, alpha) : 'transparent'
      this.colorCache.set(key, c)
    }
    return c
  }

  private opacityOf(r: Rect, now: number): number {
    const base = OPACITY[r.band.style]
    if (r.fadeStart === 0) return base
    const t = Math.min(1, (now - r.fadeStart) / FADE_MS)
    return 1 + (OPACITY.filled - 1) * t
  }

  updateAllViews(): void {
    const param = this.param
    if (!param) {
      this.rectCount = 0
      return
    }
    const chart = param.chart as IChartApi
    const time = chart.timeScale()
    const series = param.series
    const first = series.dataByIndex(0)?.time as UTCTimestamp | undefined
    // The same inputs as last time: the views are still right.
    const range = time.getVisibleLogicalRange()
    const key = this.viewKey.next
    key.length = 0
    key.push(
      range ? range.from : NaN,
      range ? range.to : NaN,
      time.width(),
      series.getPane().getHeight(),
      first ?? NaN,
      this.bands.length,
    )
    const n = this.bands.length
    if (n > 0) {
      // Two bands' prices pin down how prices map to y, the scale's range, mode and margins.
      key.push(
        series.priceToCoordinate(this.bands[0]!.high) ?? NaN,
        series.priceToCoordinate(this.bands[n >> 1]!.low) ?? NaN,
      )
    }
    if (this.viewKey.same()) return
    this.rectCount = 0
    for (const list of this.byStyle) list.length = 0
    this.fading.length = 0
    const spacing = currentBarSpacing(chart)
    // Zoomed out, only the selected band is drawn, so its outline matches the autoscale.
    const onlySelected = spacing < this.look.minBarSpacing
    if (onlySelected && this.selected === null) return
    const width = time.width()
    const height = series.getPane().getHeight()
    const toX = (t: UTCTimestamp): number | null => {
      // timeToIndex clamps a time before the first bar: the shared mapping extrapolates instead.
      const index = this.timeToLogical ? this.timeToLogical(t) : time.timeToIndex(t, true)
      return index === null ? null : logicalToX(time, index)
    }
    for (const band of this.bands) {
      if (onlySelected && band.id !== this.selected) continue
      const x1 = toX(band.from) ?? 0
      const x2 = band.to === null ? width : (toX(band.to) ?? width)
      if (x2 < 0 || x1 > width) continue
      const yHigh = series.priceToCoordinate(band.high)
      const yLow = series.priceToCoordinate(band.low)
      if (yHigh === null || yLow === null) continue
      const top = Math.min(yHigh, yLow)
      const bottom = Math.max(yHigh, yLow)
      // Above or below the visible prices: nothing to draw, label or hit.
      if (bottom < 0 || top > height) continue
      let rect = this.rects[this.rectCount]
      if (!rect) {
        rect = { band, x1: 0, x2: 0, top: 0, bottom: 0, fadeStart: 0 }
        this.rects[this.rectCount] = rect
      }
      rect.band = band
      rect.x1 = x1
      rect.x2 = x2
      rect.top = top
      rect.bottom = bottom
      rect.fadeStart = this.fades.get(band.id) ?? 0
      if (rect.fadeStart !== 0) this.fading.push(this.rectCount)
      else this.byStyle[STYLES.indexOf(band.style)]!.push(this.rectCount)
      this.rectCount++
    }
  }

  private readonly fillRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => {
      if (!this.colors || this.palettes.length === 0) return
      const now = typeof performance !== 'undefined' ? performance.now() : Date.now()
      let fading = false
      target.useBitmapCoordinateSpace(
        ({ context, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
          const px = Math.max(1, Math.round(vr))
          // One path and one fill per colour and style, not four fills per band.
          for (let s = 0; s < STYLES.length; s++) {
            const list = this.byStyle[s]!
            if (list.length === 0) continue
            const p = this.palettes[s]!
            context.fillStyle = p.fill
            context.beginPath()
            for (const i of list) {
              const r = this.rects[i]!
              const top = Math.round(r.top * vr)
              context.rect(
                Math.round(r.x1 * hr),
                top,
                Math.max(1, Math.round((r.x2 - r.x1) * hr)),
                Math.max(1, Math.round(r.bottom * vr) - top),
              )
            }
            context.fill()
            context.fillStyle = p.part
            context.beginPath()
            let any = false
            for (const i of list) {
              const r = this.rects[i]!
              const b = r.band
              if (b.status !== 'partial' || b.fillPct <= 0) continue
              // The penetrated part, from the near edge towards the target.
              const top = Math.round(r.top * vr)
              const bottom = Math.round(r.bottom * vr)
              const part = Math.max(
                1,
                Math.round(Math.max(1, bottom - top) * Math.min(1, b.fillPct)),
              )
              context.rect(
                Math.round(r.x1 * hr),
                b.direction === 'up' ? top : bottom - part,
                Math.max(1, Math.round((r.x2 - r.x1) * hr)),
                part,
              )
              any = true
            }
            if (any) context.fill()
            // The near edge is faint, the target edge solid.
            context.fillStyle = p.near
            context.beginPath()
            for (const i of list) {
              const r = this.rects[i]!
              const w = Math.max(1, Math.round((r.x2 - r.x1) * hr))
              const top = Math.round(r.top * vr)
              context.rect(
                Math.round(r.x1 * hr),
                r.band.direction === 'up' ? top : Math.round(r.bottom * vr) - px,
                w,
                px,
              )
            }
            context.fill()
            context.fillStyle = p.target
            context.beginPath()
            for (const i of list) {
              const r = this.rects[i]!
              const w = Math.max(1, Math.round((r.x2 - r.x1) * hr))
              const top = Math.round(r.top * vr)
              context.rect(
                Math.round(r.x1 * hr),
                r.band.direction === 'up' ? Math.round(r.bottom * vr) - px : top,
                w,
                px,
              )
            }
            context.fill()
          }
          // A band that is fading to its filled look: its own opacity, drawn singly.
          for (const i of this.fading) {
            const r = this.rects[i]!
            const b = r.band
            if (now - r.fadeStart < FADE_MS) fading = true
            const opacity = this.opacityOf(r, now)
            const left = Math.round(r.x1 * hr)
            const w = Math.max(1, Math.round((r.x2 - r.x1) * hr))
            const top = Math.round(r.top * vr)
            const bottom = Math.round(r.bottom * vr)
            const height = Math.max(1, bottom - top)
            const up = b.direction === 'up'
            context.fillStyle = this.color(this.look.fillAlpha * opacity)
            context.fillRect(left, top, w, height)
            context.fillStyle = this.color(0.4 * opacity)
            context.fillRect(left, up ? top : bottom - px, w, px)
            context.fillStyle = this.color(opacity)
            context.fillRect(left, up ? bottom - px : top, w, px)
          }
        },
      )
      if (fading && this.param && !this.frame) {
        this.frame = requestAnimationFrame(() => {
          this.frame = 0
          this.param?.requestUpdate()
        })
      }
    },
  }

  private readonly outlineRenderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => {
      const colors = this.colors
      if (!colors) return
      const selectedRect = this.selected === null ? null : this.findRect(this.selected)
      if (selectedRect) {
        target.useBitmapCoordinateSpace(
          ({ context, horizontalPixelRatio: hr, verticalPixelRatio: vr }) => {
            context.strokeStyle = colors.tone('accent')
            context.lineWidth = Math.max(1, 1.5 * hr)
            context.strokeRect(
              Math.round(selectedRect.x1 * hr) + 0.5,
              Math.round(selectedRect.top * vr) + 0.5,
              Math.max(1, Math.round((selectedRect.x2 - selectedRect.x1) * hr)),
              Math.max(1, Math.round((selectedRect.bottom - selectedRect.top) * vr)),
            )
          },
        )
      }
    },
  }

  private findRect(id: string): Rect | null {
    for (let i = 0; i < this.rectCount; i++)
      if (this.rects[i]!.band.id === id) return this.rects[i]!
    return null
  }

  private readonly fillView = { zOrder: () => 'bottom' as const, renderer: () => this.fillRenderer }
  private readonly outlineView = {
    zOrder: () => 'top' as const,
    renderer: () => this.outlineRenderer,
  }
  private readonly views = [this.fillView, this.outlineView]

  paneViews() {
    return this.views
  }

  /** The library passes no reach; a finger does, and gets the nearest shape and its distance. */
  hitTest(x: number, y: number, finger?: number) {
    if (finger !== undefined) return this.touchHit(x, y, finger)
    for (let i = 0; i < this.rectCount; i++) {
      const r = this.rects[i]!
      if (x >= r.x1 && x <= r.x2 && y >= r.top && y <= r.bottom) {
        return {
          externalId: r.band.id,
          zOrder: 'bottom' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 0,
        }
      }
    }
    return null
  }

  private touchHit(x: number, y: number, reach: number): TouchHit | null {
    const hits: TouchHit[] = []
    for (let i = 0; i < this.rectCount; i++) {
      const r = this.rects[i]!
      const distance = rectDistance(x, y, r.x1, r.top, r.x2, r.bottom)
      if (distance > reach) continue
      hits.push({
        externalId: r.band.id,
        zOrder: 'bottom',
        cursorStyle: 'pointer',
        hitTestPriority: 0,
        distance,
      })
    }
    return nearest(hits)
  }

  /** Only the selected gap moves the price scale. */
  autoscaleInfo() {
    const b = this.selectedBand
    return b ? { priceRange: { minValue: b.low, maxValue: b.high } } : null
  }
}
