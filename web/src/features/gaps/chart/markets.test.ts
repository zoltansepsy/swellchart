import { describe, expect, it } from 'vitest'

import { gapMarketFor } from '@/features/gaps/chart/markets'
import { instruments } from '@/test/fixtures'

const get = (symbol: string, venue?: string) =>
  instruments.find((i) => i.symbol === symbol && (!venue || i.venue === venue))!

describe('gapMarketFor', () => {
  it('shows BTC CME gaps on every BTC chart, approximately off the CME chart', () => {
    expect(gapMarketFor(get('BTC'), instruments)).toEqual({
      key: 'BTC@cme-continuous',
      approximate: false,
    })
    expect(gapMarketFor(get('BTCUSDT', 'binance'), instruments)).toEqual({
      key: 'BTC@cme-continuous',
      approximate: true,
    })
    expect(gapMarketFor(get('BTCUSDT', 'bybit'), instruments)).toEqual({
      key: 'BTC@cme-continuous',
      approximate: true,
    })
    expect(gapMarketFor(get('BTCUSD'), instruments)).toEqual({
      key: 'BTC@cme-continuous',
      approximate: true,
    })
  })

  it('gives a CME market its own gaps, MBT included', () => {
    expect(gapMarketFor(get('ES'), instruments)).toEqual({
      key: 'ES@cme-continuous',
      approximate: false,
    })
    expect(gapMarketFor(get('MBT'), instruments)).toEqual({
      key: 'MBT@cme-continuous',
      approximate: false,
    })
  })

  it('has none for an unknown base', () => {
    const eth = { ...get('BTCUSDT', 'binance'), symbol: 'ETHUSDT', key: 'ETHUSDT@binance-spot' }
    expect(gapMarketFor(eth, instruments)).toBeNull()
  })
})
