import type {
  IChartApi,
  ISeriesPrimitive,
  Logical,
  IPrimitivePaneRenderer,
  SeriesAttachedParameter,
  SeriesType,
  Time,
  UTCTimestamp,
} from 'lightweight-charts'

import { nearest, rectDistance } from '@/features/chart/clickTarget'
import { CHART_FONT, type ChartColors } from '@/features/chart/colors'
import { currentBarSpacing } from '@/features/chart/barSpacing'
import { logicalToX } from '@/features/chart/logicalToX'
import type { Tone } from '@/features/chart/overlays/types'

// Over the band's own fill.
const WINDOW_ALPHA = 0.18

type DrawTarget = Parameters<IPrimitivePaneRenderer['draw']>[0]

export interface Zone {
  id: string
  from: UTCTimestamp
  /** null: extends to the right edge. */
  to: UTCTimestamp | null
  low: number
  high: number
  tone: Tone
  /** A stronger fill between these times, within the band; they may lie after the last bar. */
  window?: { from: UTCTimestamp; to: UTCTimestamp }
  /** Default 0.12. */
  fillAlpha?: number
  /** Default 1; filled gaps fade. */
  opacity?: number
  label?: string
  /** Hidden when the bar spacing is below this (zoomed far out). */
  minBarSpacing?: number
}

interface Rect {
  zone: Zone
  x1: number
  x2: number
  y1: number
  y2: number
  /** The x of the window's edges, when the zone has one and they are known. */
  window?: [number, number]
}

/**
 * A price band between two times, the example overlay for gaps (#18) and target zones (#21).
 * Coordinates are computed in updateAllViews (called on pan and zoom); drawing allocates nothing
 * beyond the rectangles, and the band redraws only when its zones or colours change.
 */
export class ZonePrimitive implements ISeriesPrimitive {
  private zones: readonly Zone[] = []
  private rects: Rect[] = []
  private param: SeriesAttachedParameter<Time, SeriesType> | null = null
  private colors: ChartColors | null = null
  private readonly timeToLogical: ((time: number) => Logical | null) | null

  /** `timeToLogical` places the times of a zone's `window`, also after the last bar. */
  constructor(timeToLogical: ((time: number) => Logical | null) | null = null) {
    this.timeToLogical = timeToLogical
  }

  private readonly renderer: IPrimitivePaneRenderer = {
    draw: (target: DrawTarget) => {
      const colors = this.colors
      if (!colors) return
      const rects = this.rects
      target.useBitmapCoordinateSpace(
        ({ context, horizontalPixelRatio: h, verticalPixelRatio: v }) => {
          for (const { zone, x1, x2, y1, y2, window } of rects) {
            const top = Math.round(Math.min(y1, y2) * v)
            const bottom = Math.round(Math.max(y1, y2) * v)
            const left = Math.round(x1 * h)
            const width = Math.max(1, Math.round((x2 - x1) * h))
            const fade = zone.opacity ?? 1
            context.fillStyle = colors.tone(zone.tone, (zone.fillAlpha ?? 0.12) * fade)
            context.fillRect(left, top, width, Math.max(1, bottom - top))
            if (window) {
              const from = Math.round(Math.max(window[0], x1) * h)
              const to = Math.round(Math.min(window[1], x2) * h)
              if (to > from) {
                context.fillStyle = colors.tone(zone.tone, WINDOW_ALPHA * fade)
                context.fillRect(from, top, to - from, Math.max(1, bottom - top))
              }
            }
            context.fillStyle = colors.tone(zone.tone, 0.6 * fade)
            context.fillRect(left, top, width, Math.max(1, Math.round(v)))
            context.fillRect(
              left,
              bottom - Math.max(1, Math.round(v)),
              width,
              Math.max(1, Math.round(v)),
            )
          }
        },
      )
      target.useMediaCoordinateSpace(({ context }) => {
        context.font = `12px ${CHART_FONT}`
        context.textBaseline = 'middle'
        for (const { zone, x1, y1, y2 } of rects) {
          if (!zone.label) continue
          const height = Math.abs(y2 - y1)
          const y = height >= 14 ? Math.min(y1, y2) + height / 2 : Math.min(y1, y2) - 8
          context.fillStyle = colors.tone(zone.tone, zone.opacity ?? 1)
          context.fillText(zone.label, Math.max(x1, 0) + 6, y)
        }
      })
    },
  }
  private readonly view = { zOrder: () => 'bottom' as const, renderer: () => this.renderer }
  private readonly views = [this.view]

  /** Redraws only when the zones changed (by value). */
  setZones(zones: readonly Zone[]) {
    if (sameZones(this.zones, zones)) return
    this.zones = zones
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
    this.rects = []
  }

  updateAllViews() {
    const param = this.param
    if (!param) return
    const time = param.chart.timeScale()
    const spacing = currentBarSpacing(param.chart as IChartApi)
    const width = time.width()
    const toX = (t: UTCTimestamp) => {
      const index = time.timeToIndex(t, true)
      return index === null ? null : time.logicalToCoordinate(index as unknown as Logical)
    }
    // Not `toX`: that snaps a time after the last bar to the last bar.
    const windowX = (t: UTCTimestamp) => {
      const logical = this.timeToLogical?.(t) ?? null
      return logical === null ? null : logicalToX(time, logical)
    }
    const rects: Rect[] = []
    for (const zone of this.zones) {
      if (zone.minBarSpacing !== undefined && spacing < zone.minBarSpacing) continue
      const y1 = param.series.priceToCoordinate(zone.high)
      const y2 = param.series.priceToCoordinate(zone.low)
      if (y1 === null || y2 === null) continue
      const x1 = toX(zone.from) ?? 0
      const x2 = zone.to === null ? width : (toX(zone.to) ?? width)
      if (x2 < 0 || x1 > width) continue
      const from = zone.window ? windowX(zone.window.from) : null
      const to = zone.window ? windowX(zone.window.to) : null
      const window: [number, number] | undefined =
        from === null || to === null ? undefined : [from, to]
      rects.push({ zone, x1, x2, y1, y2, window })
    }
    this.rects = rects
  }

  paneViews() {
    return this.views
  }

  /** The library passes no reach; a finger does, and gets the nearest band and its distance. */
  hitTest(x: number, y: number, finger?: number) {
    if (finger !== undefined) {
      return nearest(
        this.rects.map((r) => {
          const distance = rectDistance(x, y, r.x1, r.y1, r.x2, r.y2)
          if (distance > finger) return null
          return {
            externalId: r.zone.id,
            zOrder: 'bottom' as const,
            cursorStyle: 'pointer',
            hitTestPriority: 0,
            distance,
          }
        }),
      )
    }
    for (const r of this.rects) {
      if (x >= r.x1 && x <= r.x2 && y >= Math.min(r.y1, r.y2) && y <= Math.max(r.y1, r.y2)) {
        return {
          externalId: r.zone.id,
          zOrder: 'bottom' as const,
          cursorStyle: 'pointer',
          hitTestPriority: 0,
        }
      }
    }
    return null
  }
}

function sameZones(a: readonly Zone[], b: readonly Zone[]): boolean {
  if (a === b) return true
  if (a.length !== b.length) return false
  return a.every((z, i) => {
    const o = b[i]!
    return (
      z.id === o.id &&
      z.from === o.from &&
      z.to === o.to &&
      z.window?.from === o.window?.from &&
      z.window?.to === o.window?.to &&
      z.low === o.low &&
      z.high === o.high &&
      z.tone === o.tone &&
      z.fillAlpha === o.fillAlpha &&
      z.opacity === o.opacity &&
      z.label === o.label &&
      z.minBarSpacing === o.minBarSpacing
    )
  })
}
