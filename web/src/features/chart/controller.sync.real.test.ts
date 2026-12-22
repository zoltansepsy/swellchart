import type { MouseEventParams } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { fixtureBars } from '@/test/candles'

// The real Lightweight Charts in jsdom (see controller.real.test.ts): what makes a crosshair move
// the user's, and what following another chart does, on the library itself.
function stubCanvas() {
  const context = new Proxy(
    { measureText: () => ({ width: 10 }), canvas: null },
    {
      get: (target, key) => (key in target ? target[key as keyof typeof target] : () => undefined),
    },
  )
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    context as unknown as CanvasRenderingContext2D,
  )
}

const colors = {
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

let frames: FrameRequestCallback[] = []
const runFrames = () => {
  const run = frames
  frames = []
  run.forEach((f) => f(0))
}

beforeEach(() => {
  stubCanvas()
  frames = []
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => frames.push(cb))
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function make(tf: '1h' | '4h', count = 300) {
  const container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: 800 })
  Object.defineProperty(container, 'clientHeight', { value: 600 })
  container.getBoundingClientRect = () => new DOMRect(0, 0, 800, 600)
  document.body.append(container)
  const store = createChartStore()
  const controller = new ChartController({
    container,
    colors,
    config: { decimals: 2, tickSize: 0.01, timeframe: tf },
    store,
    onNearStart: vi.fn(),
    onAnnounce: vi.fn(),
  })
  const bars = fixtureBars({ count, tf })
  controller.setData('k', bars, [])
  // The library lays out its price scales when it paints.
  runFrames()
  return { controller, store, bars, container }
}

/** What the library calls with a pointer move (`sourceEvent`) or after a model update. */
function move(controller: ChartController, index: number, user: boolean) {
  const fire = (
    controller as unknown as { onCrosshair: (param: Partial<MouseEventParams>) => void }
  ).onCrosshair
  fire({
    logical: index as MouseEventParams['logical'],
    point: { x: 10, y: 10 } as MouseEventParams['point'],
    paneIndex: 0,
    ...(user ? { sourceEvent: {} as MouseEventParams['sourceEvent'] } : {}),
  })
}

describe('followCursor on the real library', () => {
  it('puts the crosshair on the bar containing the time and does not notify user listeners', () => {
    const { controller, store, bars, container } = make('4h')
    const listener = vi.fn()
    controller.subscribeUserCursor(listener)
    const index = bars.length - 3
    controller.followCursor(bars[index]!.time + 3600, 150)
    expect(store.getState().crosshair?.bar.time).toBe(bars[index]!.time)
    expect(store.getState().crosshairPrice).toBe(150)
    expect(listener).not.toHaveBeenCalled()
    controller.destroy()
    container.remove()
  })

  it('clears for null, for a time before the first bar and for a bar off screen', () => {
    const { controller, store, bars, container } = make('4h', 2000)
    controller.followCursor(bars.at(-1)!.time, null)
    expect(store.getState().crosshair).not.toBeNull()
    controller.followCursor(null, null)
    expect(store.getState().crosshair).toBeNull()
    controller.followCursor(bars.at(-1)!.time, null)
    controller.followCursor(bars[0]!.time - 4 * 3600, null)
    expect(store.getState().crosshair).toBeNull()
    // The view shows the newest bars of 2,000: the first one is far off screen.
    controller.followCursor(bars[0]!.time, null)
    expect(store.getState().crosshair).toBeNull()
    controller.destroy()
    container.remove()
  })
})

describe('user cursor events on the real library', () => {
  it('emits once per frame for a move with sourceEvent, and never for one without', () => {
    const { controller, bars, container } = make('1h')
    const listener = vi.fn()
    controller.subscribeUserCursor(listener)
    move(controller, 10, false)
    runFrames()
    expect(listener).not.toHaveBeenCalled()
    move(controller, 11, true)
    move(controller, 12, true)
    runFrames()
    expect(listener).toHaveBeenCalledTimes(1)
    expect(listener.mock.calls[0]![0]).toBe(bars[12]!.time)
    controller.destroy()
    container.remove()
  })

  it('keeps a user move that a re-fire without sourceEvent follows in the same frame', () => {
    const { controller, container } = make('1h')
    const listener = vi.fn()
    controller.subscribeUserCursor(listener)
    move(controller, 20, true)
    move(controller, 20, false)
    runFrames()
    expect(listener).toHaveBeenCalledTimes(1)
    controller.destroy()
    container.remove()
  })

  it('emits null when the pointer leaves after a user move', () => {
    const { controller, container } = make('1h')
    const listener = vi.fn()
    controller.subscribeUserCursor(listener)
    move(controller, 20, true)
    runFrames()
    const fire = (controller as unknown as { onCrosshair: (p: object) => void }).onCrosshair
    fire({})
    runFrames()
    expect(listener).toHaveBeenLastCalledWith(null, null)
    controller.destroy()
    container.remove()
  })

  it('emits for keyboard moves and for Escape', () => {
    const { controller, bars, container } = make('1h')
    const listener = vi.fn()
    controller.subscribeUserCursor(listener)
    controller.act({ type: 'cursor', step: -1 })
    expect(listener).toHaveBeenLastCalledWith(bars.at(-1)!.time, null)
    controller.act({ type: 'cursor', step: -1 })
    expect(listener).toHaveBeenLastCalledWith(bars.at(-2)!.time, null)
    controller.act({ type: 'escape' })
    expect(listener).toHaveBeenLastCalledWith(null, null)
    controller.destroy()
    container.remove()
  })

  it('stops notifying after unsubscribe', () => {
    const { controller, container } = make('1h')
    const listener = vi.fn()
    const off = controller.subscribeUserCursor(listener)
    off()
    controller.act({ type: 'cursor', step: -1 })
    expect(listener).not.toHaveBeenCalled()
    controller.destroy()
    container.remove()
  })
})
