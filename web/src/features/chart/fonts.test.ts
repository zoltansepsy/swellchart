import type { Logical, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts'
import type { UTCTimestamp } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fakeChart } from '@/features/gaps/chart/fakes'
import { CME_LOOK, GapBandPrimitive } from '@/features/gaps/chart/GapBandPrimitive'
import type { ScenarioDrawing } from '@/features/scenarios/chart/drawing'
import { WavePrimitive } from '@/features/scenarios/chart/WavePrimitive'

/** What the canvas says a text measures: the fallback font's width, then the web font's. */
let width = 40
const listeners = new Set<() => void>()
const fontArrives = () => {
  width = 60
  for (const listener of listeners) listener()
}

beforeEach(() => {
  width = 40
  listeners.clear()
  Object.defineProperty(document, 'fonts', {
    configurable: true,
    value: {
      addEventListener: (_: 'loadingdone', f: () => void) => listeners.add(f),
      removeEventListener: (_: 'loadingdone', f: () => void) => listeners.delete(f),
    },
  })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    measureText: () => ({ width }),
  } as unknown as CanvasRenderingContext2D)
})
afterEach(() => {
  Reflect.deleteProperty(document, 'fonts')
  vi.restoreAllMocks()
})

describe('a web font that arrives after the labels were measured', () => {
  it('has the gap labels measured again, until the primitive is detached', () => {
    const fake = fakeChart()
    const primitive = new GapBandPrimitive(CME_LOOK)
    primitive.attached(fake.param)
    primitive.setBands([
      {
        id: 'gap:1',
        gapId: 1,
        from: (10 * 3600) as UTCTimestamp,
        to: null,
        low: 100,
        high: 160,
        target: 100,
        fillPct: 0,
        direction: 'up',
        status: 'open',
        style: 'open',
        label: 'full',
        shortLabel: 'short',
        approximate: false,
      },
    ])
    const labelWidth = () => {
      primitive.updateAllViews()
      return (primitive as unknown as { labels: { w: number }[] }).labels[0]!.w
    }
    // Measured when placed: nothing has been drawn.
    expect(labelWidth()).toBe(40)
    fake.requestUpdate.mockClear()
    fontArrives()
    expect(fake.requestUpdate).toHaveBeenCalled()
    expect(labelWidth()).toBe(60)
    primitive.detached()
    expect(listeners.size).toBe(0)
  })

  it('has the wave pills measured again, until the primitive is detached', () => {
    const requestUpdate = vi.fn()
    const primitive = new WavePrimitive({ timeToLogical: (t) => t as number as Logical })
    primitive.attached({
      chart: { timeScale: () => ({ width: () => 800, logicalToCoordinate: (l: number) => l }) },
      series: { priceToCoordinate: (p: number) => p },
      requestUpdate,
    } as unknown as SeriesAttachedParameter<Time, SeriesType>)
    const point = { price: 100, time: 200 as UTCTimestamp }
    const drawing: ScenarioDrawing = {
      counts: [
        {
          id: 'a',
          rank: 1,
          tone: 'invalidation',
          highlighted: true,
          start: { price: 300, time: 100 as UTCTimestamp },
          points: [{ ...point, id: 'w0', label: '1', plain: '1', side: 'below', hollow: false }],
          live: null,
        },
      ],
      invalidation: null,
      zones: [],
      tags: [],
    }
    primitive.setDrawing(drawing)
    const pillWidth = () => {
      primitive.updateAllViews()
      return (primitive as unknown as { geometry: { pills: { w: number }[] }[] }).geometry[0]!
        .pills[0]!.w
    }
    // 6 px of padding each side.
    expect(pillWidth()).toBe(52)
    requestUpdate.mockClear()
    fontArrives()
    expect(requestUpdate).toHaveBeenCalled()
    expect(pillWidth()).toBe(72)
    primitive.detached()
    expect(listeners.size).toBe(0)
  })
})
