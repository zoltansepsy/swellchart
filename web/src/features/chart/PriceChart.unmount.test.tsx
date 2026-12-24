import { render } from '@testing-library/react'
import { useEffect, useMemo } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useChart, useSeriesPrimitive } from '@/features/chart/overlays/hooks'
import { PriceChart } from '@/features/chart/PriceChart'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { fixtureBars } from '@/test/candles'
import { realColors, stubCanvas } from '@/test/realChart'

// The real library: it is the one that throws when a removed chart is redrawn.
vi.mock('@/features/chart/colors', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/features/chart/colors')>()),
  readChartColors: () => realColors,
}))

const frames = new Map<number, FrameRequestCallback>()
let nextFrame = 1
async function paint() {
  for (let i = 0; i < 5; i++) {
    await Promise.resolve()
    const due = [...frames.values()]
    frames.clear()
    due.forEach((frame) => frame(0))
  }
}

beforeEach(() => {
  stubCanvas()
  frames.clear()
  vi.stubGlobal('requestAnimationFrame', (frame: FrameRequestCallback) => {
    frames.set(nextFrame, frame)
    return nextFrame++
  })
  vi.stubGlobal('cancelAnimationFrame', (id: number) => frames.delete(id))
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

/** An overlay as the app's are: it leaves a primitive and a price line behind when it goes. */
function Overlay() {
  const { candles } = useChart()
  useSeriesPrimitive(useMemo(() => ({ paneViews: () => [] }), []))
  useEffect(() => {
    const line = candles.createPriceLine({ price: 1 })
    return () => candles.removePriceLine(line)
  }, [candles])
  return <p>overlay</p>
}

describe('leaving the chart', () => {
  it('detaches the overlays before the chart is removed', async () => {
    const view = render(
      <PriceChart
        name="BTCUSDT"
        decimals={2}
        tickSize={0.01}
        timeframe="1h"
        candles={{
          key: 'k',
          history: fixtureBars({ count: 50, tf: '1h', start: 60_000 }),
          recent: [],
          hasOlder: false,
          loadOlder: vi.fn(),
          status: 'success',
        }}
        live={createLiveTailStore()}
        panes={{ volume: true, rsi: false, macd: false }}
        liveLabel="Prices update live."
      >
        <Overlay />
      </PriceChart>,
    )
    await view.findByText('overlay')
    await paint()
    view.unmount()
    // A frame asked for after the removal would throw here.
    await expect(paint()).resolves.toBeUndefined()
  })
})
