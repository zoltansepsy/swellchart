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
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { onFontsLoaded } from '@/features/chart/fonts'
import type { Band } from '@/features/gaps/chart/model'
import { ViewKey } from '@/features/gaps/chart/viewKey'

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

export interface BandLook {
  tone: 'gap-cme' | 'gap-fvg'
  fillAlpha: number
  /** Bands are hidden below this bar spacing (zoomed far out). */
  minBarSpacing: number
  /** Labels are hidden below this bar spacing. */
  labelMinBarSpacing: number
  labelSize: number
}

export const CME_LOOK: BandLook = {
  tone: 'gap-cme',
  fillAlpha: 0.14,
  minBarSpacing: 0,
  labelMinBarSpacing: 0,
  labelSize: 11,
}
export const FVG_LOOK: BandLook = {
  tone: 'gap-fvg',
  fillAlpha: 0.08,
  minBarSpacing: 3,
  labelMinBarSpacing: 8,
  labelSize: 10,
}

export const FADE_MS = 600
const OPACITY = { open: 1, minor: 0.6, filled: 0.35 } as const
const MAX_LABELS = 80
const PLATE_ALPHA = 0.85
const ESTIMATED_CHAR = 7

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

interface Label {
  band: Band
  /** The full or the short label. */
  text: string
  rect: Rect
  x: number
  y: number
  w: number
  h: number
}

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
      p.label !== q.label ||
      p.shortLabel !== q.shortLabel ||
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
 * is filled, with a label, a faded look once filled, and an outline for the selected one. Fills
 * and edges draw at 'bottom' (under the candles); labels (on a plate) and the outline at 'top'. Coordinates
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
  private labels: Label[] = []
  private labelCount = 0
  private readonly widths = new Map<string, number>()
  private measurer: CanvasRenderingContext2D | null | undefined
  private stopFonts: (() => void) | undefined
  private readonly fades = new Map<string, number>()
  private readonly colorCache = new Map<string, string>()
  private palettes: Palette[] = []
  private labelColor = 'transparent'
  /** Rect indices by style, rebuilt each updateAllViews; rects that are fading are drawn singly. */
  private readonly byStyle: number[][] = [[], [], []]
  private readonly fading: number[] = []
  private readonly ranks: number[][] = [[], [], [], []]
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
    // Label text is never faded: WCAG AA needs the full tone; the fill and edges carry the style.
    this.labelColor = colors.tone(this.look.tone)
    this.param?.requestUpdate()
  }

  attached(param: SeriesAttachedParameter<Time, SeriesType>): void {
    this.param = param
    this.viewKey.reset()
    this.stopFonts = onFontsLoaded(() => {
      this.widths.clear()
      this.viewKey.reset()
      this.param?.requestUpdate()
    })
  }

  detached(): void {
    this.stopFonts?.()
    this.param = null
    this.viewKey.reset()
    this.rects = []
    this.rectCount = 0
    this.labelCount = 0
    this.fades.clear()
    if (this.frame && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(this.frame)
    this.frame = 0
  }

  private findSelected(): Band | null {
    if (this.selected === null) return null
    return this.bands.find((b) => b.id === this.selected) ?? null
  }

  /** Measured when placed, not when drawn: the plate and the hit box are right from the start. */
  private textWidth(text: string): number {
    const known = this.widths.get(text)
    if (known !== undefined) return known
    if (this.measurer === undefined) {
      this.measurer =
        typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d')
    }
    let w = text.length * ESTIMATED_CHAR
    if (this.measurer) {
      this.measurer.font = `${this.look.labelSize}px ${CHART_FONT}`
      w = this.measurer.measureText(text).width
    }
    this.widths.set(text, w)
    return w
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
      this.labelCount = 0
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
    this.labelCount = 0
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
      return index === null
        ? null
        : (time.logicalToCoordinate(index as unknown as Logical) as number | null)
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
    this.placeLabels(width, spacing >= this.look.labelMinBarSpacing && !onlySelected)
  }

  /** Selected first, then open, minor and filled; a label that would overlap one placed is dropped. */
  private placeLabels(width: number, all: boolean): void {
    const h = this.look.labelSize + 4
    for (const list of this.ranks) list.length = 0
    for (let i = 0; i < this.rectCount; i++) {
      const b = this.rects[i]!.band
      if (!all && b.id !== this.selected) continue
      this.ranks[
        b.id === this.selected ? 0 : b.style === 'open' ? 1 : b.style === 'minor' ? 2 : 3
      ]!.push(i)
    }
    for (const list of this.ranks) {
      for (const i of list) {
        if (this.labelCount >= MAX_LABELS) return
        const r = this.rects[i]!
        const b = r.band
        const left = Math.max(r.x1, 0)
        const full = this.textWidth(b.label)
        const short = this.textWidth(b.shortLabel)
        // The full label from the band's start; else the short one there; else the short one
        // against the pane's right edge (on its plate, over whatever lies there).
        const room = width - 6
        let text = b.label
        let w = full
        let x = left + 6
        if (x + w > room) {
          text = b.shortLabel
          w = short
          if (x + w > room) x = Math.max(0, width - w - 6)
        }
        if (b.style === 'filled' && r.x2 - left < w + 12) continue
        const rectHeight = r.bottom - r.top
        const inside = rectHeight >= 16
        const up = b.direction === 'up'
        // The label sits at the target edge: inside the band when it is tall enough, else outside.
        const y = inside ? (up ? r.bottom - 8 : r.top + 8) : up ? r.bottom + 8 : r.top - 8
        let clash = false
        for (let j = 0; j < this.labelCount; j++) {
          const o = this.labels[j]!
          if (
            x < o.x + o.w &&
            o.x < x + w &&
            y - h / 2 < o.y + o.h / 2 &&
            o.y - o.h / 2 < y + h / 2
          ) {
            clash = true
            break
          }
        }
        if (clash) continue
        let label = this.labels[this.labelCount]
        if (!label) {
          label = { band: b, text, rect: r, x, y, w, h }
          this.labels[this.labelCount] = label
        }
        this.labelCount++
        label.band = b
        label.text = text
        label.rect = r
        label.x = x
        label.y = y
        label.w = w
        label.h = h
      }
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

  private readonly labelRenderer: IPrimitivePaneRenderer = {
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
      if (this.labelCount === 0) return
      target.useMediaCoordinateSpace(({ context }) => {
        context.font = `${this.look.labelSize}px ${CHART_FONT}`
        context.textBaseline = 'middle'
        // A plate of the chart background keeps candles from showing through the text.
        context.fillStyle = colors.background
        context.globalAlpha = PLATE_ALPHA
        for (let i = 0; i < this.labelCount; i++) {
          const l = this.labels[i]!
          context.fillRect(l.x - 3, l.y - l.h / 2, l.w + 6, l.h)
        }
        context.globalAlpha = 1
        context.fillStyle = this.labelColor
        for (let i = 0; i < this.labelCount; i++) {
          const l = this.labels[i]!
          context.fillText(l.text, l.x, l.y)
        }
      })
    },
  }

  private findRect(id: string): Rect | null {
    for (let i = 0; i < this.rectCount; i++)
      if (this.rects[i]!.band.id === id) return this.rects[i]!
    return null
  }

  private readonly fillView = { zOrder: () => 'bottom' as const, renderer: () => this.fillRenderer }
  private readonly labelView = {
    zOrder: () => 'top' as const,
    renderer: () => this.labelRenderer,
  }
  private readonly views = [this.fillView, this.labelView]

  paneViews() {
    return this.views
  }

  /** The library passes no reach; a finger does, and gets the nearest shape and its distance. */
  hitTest(x: number, y: number, finger?: number) {
    if (finger !== undefined) return this.touchHit(x, y, finger)
    for (let i = 0; i < this.labelCount; i++) {
      const l = this.labels[i]!
      if (x >= l.x && x <= l.x + l.w && y >= l.y - l.h / 2 && y <= l.y + l.h / 2) {
        return {
          externalId: l.band.id,
          zOrder: 'top' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 1,
        }
      }
    }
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
    const add = (id: string, label: boolean, distance: number) => {
      if (distance > reach) return
      hits.push({
        externalId: id,
        zOrder: label ? 'top' : 'bottom',
        cursorStyle: 'pointer',
        hitTestPriority: label ? 1 : 0,
        distance,
      })
    }
    for (let i = 0; i < this.labelCount; i++) {
      const l = this.labels[i]!
      add(l.band.id, true, rectDistance(x, y, l.x, l.y - l.h / 2, l.x + l.w, l.y + l.h / 2))
    }
    for (let i = 0; i < this.rectCount; i++) {
      const r = this.rects[i]!
      add(r.band.id, false, rectDistance(x, y, r.x1, r.top, r.x2, r.bottom))
    }
    return nearest(hits)
  }

  /** Only the selected gap moves the price scale. */
  autoscaleInfo() {
    const b = this.selectedBand
    return b ? { priceRange: { minValue: b.low, maxValue: b.high } } : null
  }
}
