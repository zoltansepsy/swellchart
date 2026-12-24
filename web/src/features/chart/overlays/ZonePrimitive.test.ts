import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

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
