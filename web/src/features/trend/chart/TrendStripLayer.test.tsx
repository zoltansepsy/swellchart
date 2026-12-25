import { render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartContext } from '@/features/chart/overlays/context'
import { TrendStripLayer } from '@/features/trend/chart/TrendStripLayer'
import { TrendStripPrimitive } from '@/features/trend/chart/TrendStripPrimitive'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { fixtureBars } from '@/test/candles'
import { fakeApi } from '@/test/fakeApi'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { realChart, stubCanvas } from '@/test/realChart'
import { seedTrendHistory, trendHistory } from '@/test/trendFixtures'

const BTC = instruments[0]!
let cleanup = () => {}

beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  cleanup = () => {}
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function mount(instrument: Instrument, tf: Timeframe) {
  const chart = realChart(tf, fixtureBars({ count: 100, tf }))
  const spans = vi.spyOn(TrendStripPrimitive.prototype, 'setSpans')
  const view = render(
    <Providers seed={(c) => seedTrendHistory(c)}>
      <ChartContext.Provider value={chart.context}>
        <TrendStripLayer instrument={instrument} timeframe={tf} />
      </ChartContext.Provider>
    </Providers>,
  )
  cleanup = () => {
    view.unmount()
    chart.destroy()
  }
  return { chart, spans }
}

describe('TrendStripLayer', () => {
  it.each(['1d', '1w'] as const)('draws the history on a %s Bitcoin chart and says it', (tf) => {
    const { chart, spans } = mount(BTC, tf)
    expect(spans.mock.lastCall![0].length).toBeGreaterThan(1)
    expect([...chart.context.summaryLines.getSnapshot().values()]).toContain(
      'Trend filter: up since 20 Oct, size limit 62%, as of 21 Dec.',
    )
  })

  it.each([
    [BTC, '4h'],
    [{ ...BTC, symbol: 'ETHUSDT' }, '1d'],
  ] as const)('draws and asks nothing on another chart', (instrument, tf) => {
    const calls = fakeApi({ 'GET /trend-filter/history': [200, trendHistory] })
    const { spans } = mount(instrument, tf)
    expect(spans).not.toHaveBeenCalled()
    expect(calls).toHaveLength(0)
  })
})
