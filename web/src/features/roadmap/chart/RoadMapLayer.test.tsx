import { act, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartContext } from '@/features/chart/overlays/context'
import { RoadMapLayer } from '@/features/roadmap/chart/RoadMapLayer'
import { RoadMapPrimitive } from '@/features/roadmap/chart/RoadMapPrimitive'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import type { RoadMap } from '@/lib/roadMaps'
import { useUi } from '@/stores/ui'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { realChart, stubCanvas } from '@/test/realChart'
import { roadMapBars, roadMaps, seedRoadMaps } from '@/test/roadMapFixtures'

const SPOT = instruments.find((i) => i.key === 'BTCUSDT@binance-spot')!
const PERP = instruments.find((i) => i.key === 'BTCUSDT@bybit-perp')!

let cleanup = () => {}

beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  cleanup = () => {}
  vi.restoreAllMocks()
})

function mount(
  maps: RoadMap[],
  { instrument = SPOT, tf = '1d' }: { instrument?: Instrument; tf?: Timeframe } = {},
) {
  const chart = realChart(tf, roadMapBars(tf, 100))
  chart.store.setState({ ready: true })
  const draw = vi.spyOn(RoadMapPrimitive.prototype, 'setDrawing')
  const view = render(
    <Providers seed={(c) => seedRoadMaps(c, maps)}>
      <ChartContext.Provider value={chart.context}>
        <RoadMapLayer instrument={instrument} />
      </ChartContext.Provider>
    </Providers>,
  )
  cleanup = () => {
    view.unmount()
    chart.destroy()
  }
  /** The id of the road map drawn last, or null. */
  return () => draw.mock.lastCall?.[0]?.id ?? null
}

const newer: RoadMap = { ...roadMaps.waiting, id: 2, name: 'Newer' }

describe('RoadMapLayer', () => {
  it('draws the newest active road map of the instrument', () => {
    expect(mount([newer, roadMaps.waiting])()).toBe(2)
  })

  it('draws the selected one before it, a cancelled one too', () => {
    const drawn = mount([newer, roadMaps.cancelled])
    act(() => useUi.getState().select({ kind: 'roadmap', id: '1' }))
    expect(drawn()).toBe(1)
  })

  it.each([
    ['on 1h', { tf: '1h' as const }],
    ['on another instrument', { instrument: PERP }],
  ])('draws nothing %s', (_, options) => {
    expect(mount([roadMaps.waiting], options)()).toBeNull()
  })

  it('draws nothing when switched off', () => {
    useUi.getState().toggleRoadMap()
    expect(mount([roadMaps.waiting])()).toBeNull()
  })
})
