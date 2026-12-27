import { render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { OverlayToggles } from '@/app/shell/OverlayToggles'
import { instrumentName, isBitcoin, withData } from '@/features/instruments/instruments'
import { WatchList } from '@/features/instruments/WatchList'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'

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
        <OverlayToggles />
      </Providers>,
    )
    for (const name of [/^FVGs/, /^Wave counts$/, /^Trend filter/]) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument()
    }
    expect(screen.getByRole('button', { name: /^Gaps/ })).toBeInTheDocument()
    expect(screen.getByText(/are for Bitcoin only/)).toBeInTheDocument()
  })
})
