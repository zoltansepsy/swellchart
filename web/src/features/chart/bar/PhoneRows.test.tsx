import { act, render, screen, waitFor, within } from '@testing-library/react'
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
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import type { Position } from '@/lib/account'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { planKeys } from '@/features/plans/api'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import type { PositionRisk } from '@/lib/plans'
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
  /** What the server says each position can lose; by default 390 to the stop. */
  risk?: Partial<PositionRisk>
  stream?: LiveStatus
  /** The newest candle, instead of one far past the count's level. */
  latest?: Snapshot
  marginMode?: 'cross' | 'isolated'
}

function setup({
  instrument = BTC,
  scenarios = loaded,
  positions = [position({ instrument: BTC.key })],
  replay,
  risk,
  stream = 'live',
  latest = snap,
  marginMode = 'isolated',
}: Setup = {}) {
  const store = createChartStore()
  const setPhoneScale = vi.fn()
  const value = {
    controller: {
      setPhoneScale,
      setCompactVolume: () => {},
      setFoldedIndicators: () => {},
    } as unknown as ChartController,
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
        <PhoneRows
          slots={slots}
          instrument={instrument}
          scenarios={scenarios}
          replay={replay}
          stream={stream}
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
        seedAccount(client, { account: connected({ margin_mode: marginMode }), positions })
        client.setQueryData(planKeys.list({ limit: 1 }), {
          plans: [],
          portfolio: {
            positions: positions.map((p) => ({
              symbol: p.symbol,
              instrument: p.instrument,
              position_idx: p.position_idx,
              side: p.side,
              qty: p.qty,
              risk_usd: 390,
              basis: 'stop',
              ...risk,
            })),
          },
        })
      }}
    >
      <Screen />
    </Providers>,
  )
  act(() => store.setState({ latest }))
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
    expect(row('warnings').getByRole('button').textContent).toMatch(/1d up, 4h down/)
    const held = row('position')
    expect(held.getByText('Long 0.12 BTC, at risk')).toBeVisible()
    expect(held.getByText('$390.00')).toBeVisible()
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

  it('say when there is no stop, in the row and in the warnings', () => {
    const { row } = setup({
      positions: [position({ instrument: BTC.key, exits: [] })],
      risk: { risk_usd: null, basis: 'unlimited' },
    })
    expect(row('position').getByText('none')).toBeVisible()
    expect(row('position').getByText('No fixed limit')).toBeVisible()
    expect(row('warnings').getByText('No stop on your position')).toBeVisible()
  })

  it('name a trailing stop, never none', () => {
    const { row } = setup({
      positions: [position({ instrument: BTC.key, exits: [], trailing_stop: 500 })],
      risk: { risk_usd: null, basis: 'unlimited' },
    })
    expect(row('position').getByText('Trailing stop')).toBeVisible()
    expect(row('position').getByText('No fixed limit')).toBeVisible()
    expect(row('position').queryByText('none')).toBeNull()
    expect(row('warnings').getByText(/only a trailing stop/)).toBeVisible()
  })

  it('count the stops, on a short with isolated margin up to liquidation', () => {
    const exits = [
      { kind: 'stop', price: 104_000, qty: 0.05, source: 'order' },
      { kind: 'stop', price: 106_000, qty: 0.02, source: 'order' },
    ] as const
    const { row } = setup({
      positions: [
        position({ instrument: BTC.key, side: 'short', exits: [...exits], stop_covers_all: false }),
      ],
      risk: { risk_usd: 812.5, basis: 'liquidation' },
    })
    const held = row('position')
    expect(held.getByText('Short 0.12 BTC, at risk')).toBeVisible()
    expect(held.getByText('2 stops, first at')).toBeVisible()
    expect(held.getByText('104,000.0 (part)')).toBeVisible()
    expect(held.getByText('$812.50')).toBeVisible()
  })

  it('give a lower bound where only the margin tells', () => {
    const { row } = setup({ risk: { risk_usd: 1215, basis: 'margin' } })
    expect(row('position').getByText('At least $1,215.00')).toBeVisible()
  })

  it('say ≈ for the liquidation under cross margin', () => {
    const { row } = setup({ marginMode: 'cross' })
    expect(row('position').getByText('≈ 91,420.0')).toBeVisible()
  })

  it('mark a position that was read long ago', () => {
    const read_at = new Date(Date.now() - 3 * 3_600_000).toISOString()
    const { row } = setup({ positions: [position({ instrument: BTC.key, read_at })] })
    expect(row('position').getByText('Long 0.12 BTC, at risk, read 3 h ago')).toBeVisible()
    expect(row('warnings').getByRole('button').textContent).toMatch(/Your position was read /)
  })

  it('say a reconnecting stream at once, and warn of it after 10 s', () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { row } = setup({ stream: 'reconnecting' })
    expect(row('facts').getByText('Reconnecting…')).toBeVisible()
    expect(row('warnings').queryByText('Prices are reconnecting')).toBeNull()
    act(() => void vi.advanceTimersByTime(10_000))
    expect(row('warnings').getByText('Prices are reconnecting')).toBeVisible()
    expect(row('facts').getByRole('status')).toHaveTextContent('Prices are reconnecting')
    vi.useRealTimers()
  })

  it('mark the risk as old when it is of another size', () => {
    const { row } = setup({ risk: { qty: 0.5 } })
    expect(row('position').getByText('Long 0.12 BTC, at risk, old figure')).toBeVisible()
  })

  it('name the level that the last closed candle passed', () => {
    const { row } = setup({ positions: [] })
    expect(row('warnings').getByRole('button').textContent).toMatch(
      /Price closed below [\d,.]+, the level that cancels this count/,
    )
  })

  it('keep price and count laid out under a finger, so that the row keeps its height', () => {
    const { row, store } = setup()
    act(() => store.setState({ crosshair: snap }))
    expect(row('facts').getByText(/^O 100.0 H 112.0/)).toBeVisible()
    expect(row('facts').getByText('Main wave count').closest('.invisible')).not.toBeNull()
  })

  it('show nothing of today in a replay', async () => {
    setup({ replay: 'Replay: bars up to 18 Dec 13:00' })
    expect(screen.getByText('that day', { exact: false })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    const sheet = screen.getByRole('dialog', { name: 'Details' })
    expect(sheet).not.toHaveTextContent(/today|Next move|Next release|Your position|Road map|Trend/)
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

  it('ask for the whole count from Details, and get out of its way', async () => {
    setup()
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    await userEvent.click(screen.getByRole('button', { name: 'Whole count' }))
    expect(useWholeCount.getState().request?.scenario).toBe(counts[0])
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  })

  it('offer no whole count in replay', async () => {
    setup({ replay: 'Replay, up to 18 Dec 13:00' })
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    expect(screen.queryByRole('button', { name: 'Whole count' })).toBeNull()
  })

  it('say on a market of another coin that wave counts are for Bitcoin only', async () => {
    const ether = { ...instruments[1]!, key: 'ETHUSDT@bybit:perp', symbol: 'ETHUSDT' }
    const { row } = setup({
      instrument: ether,
      scenarios: { ...loaded, all: [], top: [], shown: [], highlighted: null },
      positions: [],
    })
    expect(row('peek').getByText(/Wave counts are for Bitcoin only/)).toBeVisible()
    expect(row('facts').queryByText(/wave count/i)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Details' }))
    const sheet = within(screen.getByRole('dialog', { name: 'Details' }))
    expect(sheet.getByText('Wave counts are for Bitcoin only.')).toBeVisible()
  })
})
