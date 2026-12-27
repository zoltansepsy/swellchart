import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { UTCTimestamp } from 'lightweight-charts'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { createChartStore, type Snapshot } from '@/features/chart/chartStore'
import type { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { createRegistry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'
import { PhoneLegend } from '@/features/chart/PhoneLegend'
import { PhoneNotes } from '@/features/chart/PhoneNotes'
import { summaryKeys } from '@/features/mtf/summary'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { countTitle } from '@/features/scenarios/format'
import { queryKeys } from '@/lib/queryKeys'
import { useUi } from '@/stores/ui'
import { connected, position, seedAccount } from '@/test/accountFixtures'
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

const scenarios: ChartScenarios = {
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

function setup({ positions = [position({ instrument: BTC.key })], feedStale = true } = {}) {
  const store = createChartStore()
  const setLegendBottom = vi.fn()
  const setReserved = vi.fn()
  const value = {
    chart: {
      priceScale: () => ({ width: () => 70 }),
      timeScale: () => ({ subscribeSizeChange: vi.fn(), unsubscribeSizeChange: vi.fn() }),
    },
    controller: { setLegendBottom, labels: { setReserved } } as unknown as ChartController,
    store,
    decimals: 1,
    timeframe: '1d',
    readoutSlots: createRegistry<string, ReadoutEntry>(),
    summaryLines: createRegistry<string, string>(),
  } as unknown as ChartContextValue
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
      }}
    >
      <ChartContext.Provider value={value}>
        <PhoneLegend
          symbol="BTCUSDT"
          name="BTCUSDT · Binance spot"
          stream="live"
          feedStale={feedStale}
          notes={(priceWarnings, reading, button) => (
            <PhoneNotes
              instrument={BTC}
              scenarios={scenarios}
              showScenarios
              priceWarnings={priceWarnings}
              reading={reading}
              button={button}
            />
          )}
        >
          <p>the rest</p>
        </PhoneLegend>
      </ChartContext.Provider>
    </Providers>,
  )
  act(() => store.setState({ latest: snap }))
  return { store, setLegendBottom, setReserved, box: within(screen.getByTestId('phone-legend')) }
}

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: BTC.key, timeframe: '1d', layoutMode: 'phone' })
})

describe('the phone chart', () => {
  it('keeps the price, the count, the warnings and the own position over the chart', () => {
    const { box } = setup()
    expect(box.getByText('BTCUSDT · 1d')).toBeVisible()
    expect(box.getByText('105.0')).toBeVisible()
    expect(box.getByText('+5.00%')).toBeVisible()
    expect(box.getByText(countTitle(counts[0]!))).toBeVisible()
    expect(box.getByText(/^Stale: no new price · \d+ more warnings$/)).toBeVisible()
    expect(
      box.getByText(
        /^Your long: stop 98,000\.0, about −390\.00 USDT if hit, before fees · liquidation 91,420\.0$/,
      ),
    ).toBeVisible()
    expect(box.queryByTestId('readout')).toBeNull()
  })

  it('says for another coin that the counts are for Bitcoin only', () => {
    render(
      <Providers>
        <ChartContext.Provider
          value={{ decimals: 1, timeframe: '1d' } as unknown as ChartContextValue}
        >
          <PhoneNotes
            instrument={{ ...BTC, key: 'ETHUSDT@bybit-perp', symbol: 'ETHUSDT' }}
            scenarios={{ ...scenarios, highlighted: null }}
            showScenarios
            priceWarnings={[]}
            reading={false}
            button={null}
          />
        </ChartContext.Provider>
      </Providers>,
    )
    expect(screen.getByText('Wave counts are for Bitcoin only')).toBeInTheDocument()
  })

  it('says when the position has no stop', () => {
    const { box } = setup({ positions: [position({ instrument: BTC.key, exits: [] })] })
    expect(box.getByText(/^Your long: no stop · liquidation/)).toBeVisible()
  })

  it('warns of a conflict in words when the prices are fine', () => {
    const { box } = setup({ feedStale: false })
    expect(box.getByText(/^Conflict with /)).toBeVisible()
  })

  it('keeps the chart names out of its room', () => {
    const { setReserved } = setup()
    expect(setReserved).toHaveBeenCalledWith('phone-legend', [expect.any(Object)])
  })

  it('makes way for the whole count asked for in the sheet', async () => {
    setup()
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    act(() => useWholeCount.getState().show(counts[0]!))
    expect(screen.queryByRole('dialog', { name: 'Details' })).toBeNull()
    act(() => useWholeCount.getState().clear())
  })

  it('opens the whole legend behind Details, which takes no room from the chart', async () => {
    const { setLegendBottom } = setup()
    const calls = setLegendBottom.mock.calls.length
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    const sheet = within(screen.getByRole('dialog', { name: 'Details' }))
    expect(sheet.getByTestId('readout')).toBeInTheDocument()
    expect(sheet.getByText('BTCUSDT · Binance spot · 1d')).toBeInTheDocument()
    expect(sheet.getByText('the rest')).toBeInTheDocument()
    expect(sheet.getByRole('button', { name: 'RSI' })).toBeInTheDocument()
    expect(setLegendBottom.mock.calls.length).toBe(calls)
    // A count chosen there opens its own sheet in this one's place.
    act(() => useUi.setState({ detailSheetOpen: true }))
    expect(screen.queryByRole('dialog', { name: 'Details' })).toBeNull()
  })

  it('shows the candle under a finger in place of the price', () => {
    const { store, box } = setup()
    act(() => store.setState({ crosshair: snap }))
    expect(box.getByText('O 100.0 · H 112.0')).toBeVisible()
    expect(box.queryByText(countTitle(counts[0]!))).toBeNull()
  })
})
