import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { UTCTimestamp } from 'lightweight-charts'
import { useState } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { PhoneSlots } from '@/features/chart/bar/rows'
import { createChartStore, type Snapshot } from '@/features/chart/chartStore'
import type { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { createRegistry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'
import { summaryKeys } from '@/features/mtf/summary'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { shortPhrase } from '@/features/scenarios/plain'
import type { Position } from '@/lib/account'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { useUi } from '@/stores/ui'
import { connected, position, seedAccount } from '@/test/accountFixtures'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores, withStale } from '@/test/fixtures'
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
}

function setup({
  instrument = BTC,
  scenarios = loaded,
  positions = [position({ instrument: BTC.key })],
  replay,
}: Setup = {}) {
  const store = createChartStore()
  const setPhoneScale = vi.fn()
  const value = {
    controller: { setPhoneScale, setCompactVolume: () => {} } as unknown as ChartController,
    store,
    decimals: 1,
    timeframe: '1d',
    readoutSlots: createRegistry<string, ReadoutEntry>(),
  } as unknown as ChartContextValue
  function Screen() {
    const [slots, setSlots] = useState<PhoneSlots>({})
    const [attach] = useState(() =>
      Object.fromEntries(
        (['facts', 'warnings', 'position', 'peek'] as const).map((name) => [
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
        <PhoneRows slots={slots} instrument={instrument} scenarios={scenarios} replay={replay} />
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
      }}
    >
      <Screen />
    </Providers>,
  )
  act(() => store.setState({ latest: snap }))
  const row = (name: string) => within(screen.getByTestId(`row-${name}`))
  return { store, row, setPhoneScale }
}

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: BTC.key, timeframe: '1d', layoutMode: 'phone' })
})

describe('the rows of the phone chart', () => {
  it('give the price, the count, the warnings, the position and the levels', () => {
    const { row } = setup()
    const facts = row('facts')
    expect(facts.getByText('Binance spot, live')).toBeVisible()
    expect(facts.getByText('105.0')).toBeVisible()
    expect(facts.getByText('↑ 5.00%').parentElement).toHaveTextContent('↑ 5.00% today')
    expect(facts.getByText('Main wave count')).toBeVisible()
    expect(facts.getByText(shortPhrase(counts[0]!))).toBeVisible()
    expect(row('warnings').getByRole('button').textContent).toMatch(/point different ways/)
    const held = row('position')
    expect(held.getByText('Long 0.12 BTC, at risk')).toBeVisible()
    expect(held.getByText('390.00 USDT')).toBeVisible()
    expect(held.getByText('98,000.0')).toBeVisible()
    expect(held.getByText('91,420.0')).toBeVisible()
    const peek = row('peek')
    expect(peek.getByText(/^Invalid (above|below)$/)).toBeVisible()
    expect(peek.getByText('Ranked first with')).toBeVisible()
    expect(peek.getByRole('button', { name: 'Details' })).toBeVisible()
  })

  it('say in the price and warning rows that no new price came', () => {
    const stale = withStale([BTC.key])[0]!
    const { row } = setup({ instrument: stale })
    expect(row('facts').getByText('no new price')).toBeVisible()
    expect(row('warnings').getByText(/^No new price since .*its alerts are paused/)).toBeVisible()
  })

  it('say when there is no stop and no fixed limit', () => {
    const { row } = setup({ positions: [position({ instrument: BTC.key, exits: [] })] })
    expect(row('position').getByText('none')).toBeVisible()
    expect(row('position').getByText('no fixed limit')).toBeVisible()
  })

  it('keep the position when its layer is off, and say that it is not drawn', () => {
    useUi.setState({ showPositions: false })
    const { row } = setup()
    expect(row('position').getByText('98,000.0')).toBeVisible()
    expect(row('warnings').getByRole('button').textContent).toMatch(/Your position is not drawn/)
  })

  it('choose a count by its chip without opening a sheet', async () => {
    const { row } = setup()
    await userEvent.click(row('peek').getByRole('radio', { name: /^Count 2/ }))
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: counts[1]!.scenario_id })
    expect(useUi.getState().detailSheetOpen).toBe(false)
  })

  it('hold everything else in Details', async () => {
    setup()
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    const sheet = within(screen.getByRole('dialog', { name: 'Details' }))
    expect(sheet.getByText(/a ranking, not a probability/)).toBeInTheDocument()
    expect(sheet.getByText('4 other counts, share of the ranking')).toBeInTheDocument()
    for (const name of ['Layers', 'Volume', 'RSI', 'MACD', 'Replay'])
      expect(sheet.getByRole('button', { name })).toBeInTheDocument()
    expect(sheet.getByText('Analysis, not advice.')).toBeInTheDocument()
  })

  it.each([
    ['switched off', { showScenarios: false }, loaded, 'Wave counts are switched off'],
    ['failed', {}, { ...loaded, status: 'error' as const }, 'Wave counts could not be loaded'],
    ['none', {}, { ...loaded, top: [], highlighted: null }, 'No wave counts on 1d yet'],
  ])('say that the counts are %s', (_name, ui, scenarios, text) => {
    useUi.setState(ui)
    const { row } = setup({ scenarios })
    expect(row('peek').getByText(text)).toBeVisible()
  })

  it('show neither live warnings nor a position in replay', () => {
    const { row } = setup({ replay: 'Replay, up to 18 Dec 13:00' })
    expect(row('facts').getByText('Replay, up to 18 Dec 13:00')).toBeVisible()
    expect(row('warnings').queryByRole('button')).toBeNull()
    expect(row('position').queryByText('98,000.0')).toBeNull()
  })

  it('give the scale the own stop, entry and take profit', () => {
    const { setPhoneScale } = setup()
    expect(setPhoneScale).toHaveBeenLastCalledWith([98_000, 101_250, 110_000])
  })
})
