import { fireEvent, render, renderHook, screen, within } from '@testing-library/react'
import { beforeAll, beforeEach, describe, expect, it } from 'vitest'

import { useShortcuts } from '@/app/useShortcuts'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { LayerList } from '@/features/chart/layers/LayerList'
import { ContextCard } from '@/features/context/ContextCard'
import { gapMarketFor } from '@/features/gaps/chart/markets'
import {
  instrumentName,
  isBitcoin,
  pickInstrument,
  shortName,
  withData,
} from '@/features/instruments/instruments'
import { WatchList } from '@/features/instruments/WatchList'
import { describeEvent } from '@/features/live/events'
import { ConflictBanner } from '@/features/mtf/ConflictBanner'
import { ScenariosScreen } from '@/features/scenarios/ScenariosScreen'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { useUi } from '@/stores/ui'
import { renderCopilot } from '@/test/CopilotHarness'
import { seedCopilot } from '@/test/copilotFixtures'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { quietReleases } from '@/test/releaseFixtures'
import { seedScenarioQueries } from '@/test/scenarioFixtures'
import { SettingsHarness } from '@/test/SettingsHarness'

// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(() => import('@/components/CommandPalette'))
beforeEach(resetStores)

const market = (
  symbol: string,
  venue: string,
  kind: Instrument['kind'],
  last_bar_close: string | null = '2026-12-21T14:00:00Z',
): Instrument => ({
  ...instruments[0]!,
  key: `${symbol}@${venue}-${kind}`,
  symbol,
  venue,
  kind,
  last_bar_close,
})

const ETHER = [
  market('ETH', 'cme', 'continuous'),
  market('ETHUSDT', 'binance', 'spot'),
  market('ETHUSDT', 'bybit', 'perp'),
]

describe('more markets', () => {
  it('names each on its own, and Bitcoin as before', () => {
    expect(ETHER.map(instrumentName)).toEqual([
      'Ether futures (CME)',
      'Ether, spot (Binance)',
      'Ether, perpetual (Bybit)',
    ])
    expect(instrumentName(market('ES', 'cme', 'continuous'))).toBe('S&P 500 futures')
    expect(instrumentName(market('BTC', 'cme', 'continuous'))).toBe('BTC · CME continuous')
    expect(instrumentName(market('BTCUSDT', 'bybit', 'perp'))).toBe('BTCUSDT · Bybit perp')
    expect(isBitcoin('BTCUSD@bitstamp-spot')).toBe(true)
    expect(isBitcoin('ETHUSDT@bybit-perp')).toBe(false)
  })

  it('lists Bitcoin, then ether, then the S&P 500 first among the rest', async () => {
    render(
      <Providers instruments={[...instruments, ...ETHER]}>
        <WatchList />
      </Providers>,
    )
    const rows = (await screen.findAllByRole('button')).map((b) => b.textContent)
    expect(rows.slice(5, 9)).toEqual([
      'Ether, spot (Binance)ETHUSDT, Binance spot',
      'Ether, perpetual (Bybit)ETHUSDT, Bybit perp',
      'Ether futures (CME)ETH, CME continuous',
      'S&P 500 futuresES, CME continuous',
    ])
    expect(within(screen.getByRole('list', { name: 'Watchlist' })).getByText('Ether')).toBeVisible()
  })

  it('leaves out a market that never delivered a bar, unless none has one', () => {
    const empty = market('ETHUSDT', 'binance', 'spot', null)
    expect(withData([...instruments, empty])).toEqual(instruments)
    expect(withData([empty])).toEqual([empty])
  })

  it('offers no wave counts, FVGs or trend filter for another coin', () => {
    useUi.setState({ instrument: 'ETHUSDT@bybit-perp' })
    render(
      <Providers>
        <LayerList />
      </Providers>,
    )
    for (const name of ['Fair value gaps', 'Wave counts', 'Trend filter']) {
      expect(screen.queryByRole('switch', { name })).not.toBeInTheDocument()
    }
    expect(screen.getByRole('switch', { name: 'CME gaps' })).toBeInTheDocument()
    expect(screen.getByText(/are for Bitcoin only/)).toBeInTheDocument()
  })
})

const PERP = 'ETHUSDT@bybit-perp'
const ethPerp = () => market('ETHUSDT', 'bybit', 'perp')
const ethSpot = () => market('ETHUSDT', 'binance', 'spot')
const all = [...instruments, ethSpot(), ethPerp()]
const onEther = () => useUi.setState({ instrument: ethPerp().key, timeframe: '1d' })

describe('what only Bitcoin has', () => {
  it.each([
    ['without an ether future watched', [ethSpot()], false],
    ['with one', [ethSpot(), market('ETH', 'cme', 'continuous')], true],
  ])('asks the copilot about ether gaps only where there are some: %s', async (_, list, asks) => {
    useUi.setState({ instrument: ethSpot().key })
    await renderCopilot({
      seed: (client) => {
        seedCopilot(client)
        client.setQueryData(queryKeys.instruments, [...instruments, ...list])
      },
    })
    expect(screen.queryByRole('button', { name: /Ether CME gaps are closest/ }) !== null).toBe(asks)
    expect(screen.queryByRole('button', { name: /count/ })).not.toBeInTheDocument()
    expect(screen.getByText(/Counts and plans are for Bitcoin only/)).toBeInTheDocument()
  })

  it('has no wave counts or switches for them in the palette', async () => {
    onEther()
    useUi.setState({ paletteOpen: true })
    render(
      <Providers instruments={all}>
        <CommandPaletteHost />
      </Providers>,
    )
    expect(await screen.findAllByRole('option', { name: /^CME gaps (on|off)/ })).not.toHaveLength(0)
    expect(screen.queryByRole('option', { name: /^Fair value gaps/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('option', { name: /^Wave counts (on|off)/ })).not.toBeInTheDocument()
    expect(
      screen.queryByText('Wave counts', { selector: '[cmdk-group-heading]' }),
    ).not.toBeInTheDocument()
  })

  it('leaves the F key without effect', () => {
    onEther()
    renderHook(useShortcuts)
    const before = useUi.getState().showFvgs
    fireEvent.keyDown(window, { key: 'f' })
    expect(useUi.getState().showFvgs).toBe(before)
    useUi.setState({ instrument: instruments[0]!.key })
    fireEvent.keyDown(window, { key: 'f' })
    expect(useUi.getState().showFvgs).toBe(!before)
  })

  it('says so in market mood', () => {
    onEther()
    render(
      <Providers seed={(c) => c.setQueryData(queryKeys.releases, quietReleases)}>
        <ContextCard />
      </Providers>,
    )
    expect(screen.getByText('The two readings below are about Bitcoin only.')).toBeInTheDocument()
  })

  it('says so above the grid', () => {
    render(<ConflictBanner conflicts={[]} analysed={false} bitcoinOnly onShow={() => {}} />)
    expect(screen.getByRole('status')).toHaveTextContent('Wave counts are for Bitcoin only.')
  })

  it('says so on the wave counts screen', async () => {
    onEther()
    render(
      <Providers
        path="/scenarios"
        instruments={all}
        seed={(c) => seedScenarioQueries(c, { instrument: PERP, tf: '1d', scenarios: [] })}
      >
        <ScenariosScreen />
      </Providers>,
    )
    expect(await screen.findByText(/Wave counts are for Bitcoin only\./)).toBeInTheDocument()
  })

  it('says so where instruments are followed', async () => {
    render(
      <SettingsHarness
        path="/settings/instruments"
        seed={(c) => c.setQueryData(queryKeys.instruments, all)}
      />,
    )
    expect(await screen.findByText(/Trade plans are made for Bitcoin only/)).toBeInTheDocument()
  })
})

describe('a market without a bar', () => {
  const off = market('BTC', 'cme', 'continuous', null)
  const list = [market('BTCUSDT', 'binance', 'spot'), off]

  it('is not listed, but Bitcoin keeps its CME gaps and a chart already on it stays', () => {
    expect(withData(list)).toHaveLength(1)
    expect(gapMarketFor(list[0]!, list)?.key).toBe(off.key)
    expect(pickInstrument(off.key, list)).toBe(off.key)
    expect(pickInstrument(null, [off, list[0]!])).toBe(list[0]!.key)
  })
})

describe('names where room or words are short', () => {
  it('tells ether spot from perpetual', () => {
    expect([ethSpot(), ethPerp(), market('ETH', 'cme', 'continuous')].map(shortName)).toEqual([
      'Ether spot',
      'Ether perp',
      'Ether futures',
    ])
    expect(shortName(instruments[0]!)).toBe('BTCUSDT')
  })

  it('names the market of a stored gap summary', () => {
    const row = {
      type: 'gap' as const,
      id: 1,
      ts: '2026-12-21T14:00:00Z',
      ref_id: '1',
      user_id: null,
      payload: { instrument: PERP, summary: `${PERP}: gap opened` },
    }
    expect(describeEvent(row, () => 'Ether, perpetual (Bybit)').detail).toBe(
      'Ether, perpetual (Bybit): gap opened',
    )
  })
})
