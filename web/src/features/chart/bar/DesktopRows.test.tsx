import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { UTCTimestamp } from 'lightweight-charts'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { DesktopRows } from '@/features/chart/bar/DesktopRows'
import type { DesktopSlots } from '@/features/chart/bar/rows'
import { createChartStore, type Snapshot } from '@/features/chart/chartStore'
import type { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { createRegistry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'
import { countPhrase } from '@/features/scenarios/plain'
import { summaryKeys } from '@/features/mtf/summary'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import type { Position } from '@/lib/account'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { planKeys } from '@/features/plans/api'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import { useUi } from '@/stores/ui'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { seedTrend } from '@/test/trendFixtures'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { markedMarketContext } from '@/test/marketContextFixtures'
import { mtfSummary } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases } from '@/test/releaseFixtures'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const BTC = instruments[0]!
const counts = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })

const snap: Snapshot = {
  index: 5,
  bar: {
    time: 1_797_811_200 as UTCTimestamp,
    open: 100,
    high: 112,
    low: 95,
    close: 105,
    volume: 1234,
    spike: false,
  },
  prevClose: 100,
  rsi: null,
  macd: null,
}

const loaded: ChartScenarios = {
  status: 'success',
  error: null,
  retry: () => {},
  all: counts,
  top: counts.slice(0, 5),
  shown: counts.slice(0, 5),
  highlighted: counts[0]!,
  extra: null,
  select: () => {},
}

interface Setup {
  instrument?: Instrument
  scenarios?: ChartScenarios
  positions?: Position[]
  replay?: string
  /** What the server says each position can lose; by default 390 to the stop. */
  stream?: LiveStatus
  /** The newest candle, instead of one far past the count's level. */
  latest?: Snapshot
  older?: string
  onRetryOlder?: () => void
  grid?: boolean
}

function setup({
  instrument = BTC,
  scenarios = loaded,
  positions = [position({ instrument: BTC.key })],
  replay,
  stream = 'live',
  latest = snap,
  older,
  onRetryOlder,
  grid,
}: Setup = {}) {
  const store = createChartStore()
  const readoutSlots = createRegistry<string, ReadoutEntry>()
  const controller = { setLegendBottom: vi.fn(), labels: { setReserved: vi.fn() } }
  const chart = {
    priceScale: () => ({ width: () => 70 }),
    timeScale: () => ({ subscribeSizeChange: vi.fn(), unsubscribeSizeChange: vi.fn() }),
  }
  const value = {
    chart,
    controller: controller as unknown as ChartController,
    store,
    decimals: 2,
    timeframe: '1d',
    readoutSlots,
  } as unknown as ChartContextValue
  function Screen() {
    const [slots, setSlots] = useState<DesktopSlots>({})
    const [attach] = useState(() =>
      Object.fromEntries(
        (['market', 'counts', 'facts'] as const).map((name) => [
          name,
          (el: HTMLDivElement | null) => setSlots((s) => ({ ...s, [name]: el })),
        ]),
      ),
    )
    return (
      <ChartContext.Provider value={value}>
        {Object.entries(attach).map(([name, ref]) => (
          <div key={name} data-testid={`row-${name}`} ref={ref} />
        ))}
        <DesktopRows
          slots={slots}
          instrument={instrument}
          scenarios={scenarios}
          replay={replay}
          stream={stream}
          older={older}
          onRetryOlder={onRetryOlder}
          grid={grid}
        />
      </ChartContext.Provider>
    )
  }
  render(
    <Providers
      seed={(client) => {
        client.setQueryData(summaryKeys.live(BTC.key, null, null), {
          asOf: null,
          summary: mtfSummary({ instrument: BTC.key, conflicts: 3 }),
        })
        client.setQueryData(queryKeys.marketContext, markedMarketContext)
        client.setQueryData(queryKeys.releases, dueSoonReleases)
        seedAccount(client, { account: connected(), positions })
        client.setQueryData(planKeys.list({ limit: 1 }), {
          plans: [],
          portfolio: { positions: [] },
        })
        seedTrend(client)
      }}
    >
      <Screen />
    </Providers>,
  )
  act(() => store.setState({ latest }))
  return { store, readoutSlots, controller }
}

const row = (name: string) => within(screen.getByTestId(`row-${name}`))

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: BTC.key, timeframe: '1d', layoutMode: 'desktop' })
})

describe('DesktopRows', () => {
  it('give the market, the counts, the levels and the warnings in their rows', () => {
    setup()
    expect(row('market').getByText('105.00')).toBeInTheDocument()
    expect(row('market').getByText('today', { exact: false })).toBeInTheDocument()
    expect(row('counts').getByRole('radiogroup', { name: 'Wave counts' })).toBeInTheDocument()
    expect(row('counts').getByText('A ranking, not a probability')).toBeInTheDocument()
    expect(row('facts').getByText(countPhrase(counts[0]!))).toBeInTheDocument()
    expect(row('facts').getByText(/^Invalid (above|below)$/)).toBeInTheDocument()
    expect(row('facts').getByRole('button', { name: /Trend filter/ })).toBeInTheDocument()
    // The stop-less fixture position or the market's mood: warnings stand in words.
    expect(row('facts').getByText(/disagree|1w|1d /, { selector: 'button' })).toBeInTheDocument()
  })

  it('say in words that a level is far from the price', () => {
    const far = { ...counts[0]!, invalidation: { ...counts[0]!.invalidation, price: 4.81 } }
    setup({ scenarios: { ...loaded, highlighted: far } })
    expect(row('facts').getByText(/far below/)).toBeInTheDocument()
  })

  it('read the newest candle, then the one under the pointer with its distances', () => {
    const { store } = setup()
    const reading = () => screen.getByTestId('chart-reading')
    expect(reading()).toHaveTextContent('Open 100.00')
    expect(reading()).toHaveTextContent('High 112.00')
    expect(reading()).toHaveTextContent('Low 95.00')
    expect(reading()).toHaveTextContent('Close 105.00')
    expect(reading()).toHaveTextContent('+5.00%')
    expect(reading()).toHaveTextContent('Volume 1.2K BTC')
    act(() => store.setState({ crosshair: snap, crosshairPrice: 103.95 }))
    expect(reading()).toHaveTextContent('Pointer 103.95: 1.00% below the price')
  })

  it('name the nearest gap under the reading', () => {
    const { readoutSlots, store } = setup()
    act(() => {
      readoutSlots.set('gaps', { slot: 'gap', provider: () => ({ price: 94.5, label: 'Gap' }) })
      store.setState({ latest: { ...snap } })
    })
    expect(screen.getByTestId('distances')).toHaveTextContent(
      'Nearest gap 94.50, 10.00% below the price',
    )
  })

  it('offer a failed older page again', async () => {
    const retry = vi.fn()
    setup({ older: 'Older candles could not be loaded', onRetryOlder: retry })
    await userEvent.click(row('market').getByRole('button', { name: 'Try again' }))
    expect(retry).toHaveBeenCalled()
  })

  it('switch an indicator from its menu', async () => {
    setup()
    await userEvent.click(row('market').getByRole('button', { name: /Indicators/ }))
    await userEvent.click(screen.getByRole('button', { name: /RSI/ }))
    expect(useUi.getState().panes.rsi).toBe(true)
  })

  it('show nothing of today in a replay', () => {
    setup({ replay: 'Replay: up to 21 Dec', stream: 'unavailable' })
    expect(row('market').getByText('Replay: up to 21 Dec')).toBeInTheDocument()
    expect(row('facts').queryByRole('button', { name: /Trend filter/ })).not.toBeInTheDocument()
    expect(row('market').queryByRole('button', { name: 'Replay' })).not.toBeInTheDocument()
  })

  it('keep the trend filter to Bitcoin charts', () => {
    const other = instruments.find((i) => !i.symbol.startsWith('BTC'))!
    setup({ instrument: other, positions: [] })
    expect(row('facts').queryByRole('button', { name: /Trend filter/ })).not.toBeInTheDocument()
  })

  it('leave the reading and the counts to the charts of the grid', () => {
    setup({ grid: true })
    expect(screen.queryByTestId('chart-reading')).not.toBeInTheDocument()
    expect(row('facts').queryByText(countPhrase(counts[0]!))).not.toBeInTheDocument()
  })
})
