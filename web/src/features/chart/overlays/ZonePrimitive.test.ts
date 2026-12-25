import type { Logical, UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it, vi } from 'vitest'

import { ZonePrimitive } from '@/features/chart/overlays/ZonePrimitive'
import { fakeChart } from '@/features/gaps/chart/fakes'

describe('ZonePrimitive under a finger', () => {
  it('reaches a band 16 px off and no further', () => {
    const primitive = new ZonePrimitive()
    primitive.attached(fakeChart().param)
    // Prices 100 and 160 are y 900 and 840; the band runs from x 80 to the right edge at 800.
    primitive.setZones([
      { id: 'z', from: (10 * 3600) as UTCTimestamp, to: null, low: 100, high: 160, tone: 'target' },
    ])
    primitive.updateAllViews()
    const at = (x: number, y: number) => primitive.hitTest(x, y, 16)?.externalId
    expect(at(400, 870)).toBe('z')
    expect(at(400, 824)).toBe('z')
    expect(at(400, 823)).toBeUndefined()
    expect(at(400, 916)).toBe('z')
    expect(at(400, 917)).toBeUndefined()
    expect(at(64, 870)).toBe('z')
    expect(at(63, 870)).toBeUndefined()
  })
})

describe('ZonePrimitive time window', () => {
  it('draws it at its own times, also after the last bar', () => {
    const fake = fakeChart()
    // 100 hourly bars over 800 px: bar i is at x = 8i, and time t at bar t / 3600.
    const primitive = new ZonePrimitive((t) => (t / 3600) as Logical)
    primitive.attached(fake.param)
    primitive.applyColors({ tone: (_: string, alpha: number) => `rgba(${alpha})` } as never)
    primitive.setZones([
      {
        id: 'z',
        from: (10 * 3600) as UTCTimestamp,
        to: null,
        low: 100,
        high: 160,
        tone: 'target',
        window: {
          from: (99.5 * 3600) as UTCTimestamp,
          to: (120 * 3600) as UTCTimestamp,
        },
      },
    ])
    fake.setRange({ from: 50, to: 150 })
    primitive.updateAllViews()
    const fillRect = vi.fn()
    const context = { fillRect, fillText: vi.fn(), fillStyle: '' }
    const renderer = primitive.paneViews()[0]!.renderer()
    renderer.draw({
      useBitmapCoordinateSpace: (run: (scope: unknown) => void) =>
        run({ context, horizontalPixelRatio: 1, verticalPixelRatio: 1 }),
      useMediaCoordinateSpace: (run: (scope: unknown) => void) => run({ context }),
    } as never)
    // Bars 99.5 and 120 of the range 50..150: x 396 to 560, past the last bar's x.
    expect(fillRect).toHaveBeenCalledWith(396, 840, 164, 60)
  })
})
