import type { ISeriesPrimitive } from 'lightweight-charts'
import { vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import type { ChartContextValue } from '@/features/chart/overlays/context'
import type { Timeframe } from '@/lib/contract'

/** A stub 2D context, so the real Lightweight Charts can run in jsdom. */
export function stubCanvas(measure: (text: string) => number = () => 10) {
  const context = new Proxy(
    { measureText: (text: string) => ({ width: measure(text) }), canvas: null },
    {
      get: (target, key) => (key in target ? target[key as keyof typeof target] : () => undefined),
    },
  )
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    context as unknown as CanvasRenderingContext2D,
  )
}

export const realColors = {
  background: '#000',
  text: '#fff',
  grid: '#111',
  border: '#222',
  crosshair: '#333',
  crosshairLabel: '#444',
  bull: '#0f0',
  bear: '#f00',
  bullFill: '#0f08',
  bearFill: '#f008',
  warning: '#ff0',
  indicator: '#888',
  indicatorSignal: '#777',
  guide: '#666',
  accent: '#00f',
  tone: () => '#abc',
} as ChartColors

/** A real chart controller in jsdom, 800 × 600 unless said, holding `bars`. */
export function realChart(tf: Timeframe, bars: readonly Bar[], width = 800, height = 600) {
  const container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: width })
  Object.defineProperty(container, 'clientHeight', { value: height })
  container.getBoundingClientRect = () => new DOMRect(0, 0, width, height)
  document.body.append(container)
  const store = createChartStore()
  const controller = new ChartController({
    container,
    colors: realColors,
    config: { decimals: 2, tickSize: 0.01, timeframe: tf },
    store,
    onNearStart: vi.fn(),
    onAnnounce: vi.fn(),
  })
  controller.setData('k', bars, [])
  const context: ChartContextValue = {
    controller,
    chart: controller.chart,
    candles: controller.candles,
    colors: realColors,
    decimals: 2,
    timeframe: tf,
    store,
    readoutSlots: controller.readoutSlots,
    summaryLines: controller.summaryLines,
    marks: controller.marks,
    timeToX: (t) => controller.timeToX(t),
  }
  return {
    controller,
    store,
    context,
    destroy() {
      controller.destroy()
      container.remove()
    },
  }
}

/**
 * The canvas calls a primitive makes when it lays out and draws itself now, at a pixel ratio of 1:
 * each as [method, ...arguments].
 */
export function drawnBy(primitive: ISeriesPrimitive): [string, ...number[]][] {
  const calls: [string, ...number[]][] = []
  const context = new Proxy({} as Record<string | symbol, unknown>, {
    get: (target, key) =>
      key in target
        ? target[key]
        : (...args: number[]) => {
            calls.push([String(key), ...args])
            return { width: 10 }
          },
  })
  const size = { width: 800, height: 600 }
  const scope = {
    context,
    horizontalPixelRatio: 1,
    verticalPixelRatio: 1,
    bitmapSize: size,
    mediaSize: size,
  }
  const run = (draw: (s: typeof scope) => void) => draw(scope)
  const target = { useBitmapCoordinateSpace: run, useMediaCoordinateSpace: run }
  primitive.updateAllViews?.()
  for (const view of primitive.paneViews?.() ?? []) view.renderer()?.draw(target as never)
  return calls
}
