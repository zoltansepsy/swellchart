import { describe, expect, it } from 'vitest'

import { BYBIT_INTERVAL, binanceSpot, bybitLinear, liveSourceFor } from '@/features/prices/sources'
import { TIMEFRAMES } from '@/stores/ui'

const binanceMessage = (over: Record<string, unknown> = {}, top: Record<string, unknown> = {}) => ({
  e: 'kline',
  E: 1,
  s: 'BTCUSDT',
  k: {
    t: 1797811200000,
    i: '1h',
    o: '100',
    h: '110.5',
    l: '99',
    c: '105',
    v: '12.5',
    x: false,
    ...over,
  },
  ...top,
})

describe('binance spot', () => {
  it('lowercases the symbol and uses the interval', () => {
    expect(binanceSpot.url('BTCUSDT', '4h')).toBe(
      'wss://data-stream.binance.vision/ws/btcusdt@kline_4h',
    )
    expect(binanceSpot.subscribe).toBeUndefined()
  })

  it('parses a kline message', () => {
    expect(binanceSpot.parse(binanceMessage(), '1h', 'BTCUSDT')).toEqual({
      bar: {
        time: 1797811200,
        open: 100,
        high: 110.5,
        low: 99,
        close: 105,
        volume: 12.5,
        spike: false,
      },
      closed: false,
    })
    expect(binanceSpot.parse(binanceMessage({ x: true }), '1h', 'BTCUSDT')?.closed).toBe(true)
  })

  it('rejects the wrong interval, other events and non-finite numbers', () => {
    expect(binanceSpot.parse(binanceMessage({ i: '1d' }), '1h', 'BTCUSDT')).toBeNull()
    expect(binanceSpot.parse(binanceMessage({}, { e: 'trade' }), '1h', 'BTCUSDT')).toBeNull()
    expect(binanceSpot.parse(binanceMessage({ c: 'NaN' }), '1h', 'BTCUSDT')).toBeNull()
    expect(binanceSpot.parse(binanceMessage({ h: 'Infinity' }), '1h', 'BTCUSDT')).toBeNull()
    expect(binanceSpot.parse(binanceMessage({ x: 'false' }), '1h', 'BTCUSDT')).toBeNull()
    expect(binanceSpot.parse(null, '1h', 'BTCUSDT')).toBeNull()
    expect(binanceSpot.parse('kline', '1h', 'BTCUSDT')).toBeNull()
  })
})

const bybitMessage = (over: Record<string, unknown> = {}, top: Record<string, unknown> = {}) => ({
  topic: 'kline.60.BTCUSDT',
  type: 'snapshot',
  ts: 1797811300000,
  data: [
    {
      start: 1797811200000,
      end: 1797814799999,
      interval: '60',
      open: '100',
      close: '105',
      high: '110.5',
      low: '99',
      volume: '12.5',
      turnover: '1300',
      confirm: false,
      timestamp: 1797811299000,
      ...over,
    },
  ],
  ...top,
})

describe('bybit linear', () => {
  it('connects to the public linear stream and subscribes after opening', () => {
    expect(bybitLinear.url('BTCUSDT', '1h')).toBe('wss://stream.bybit.com/v5/public/linear')
    expect(JSON.parse(bybitLinear.subscribe!('BTCUSDT', '1h'))).toEqual({
      op: 'subscribe',
      args: ['kline.60.BTCUSDT'],
    })
  })

  it('pings every 20 seconds', () => {
    expect(JSON.parse(bybitLinear.heartbeat!.message)).toEqual({ op: 'ping' })
    expect(bybitLinear.heartbeat!.everyMs).toBe(20_000)
  })

  it('maps every timeframe to a Bybit interval', () => {
    expect(BYBIT_INTERVAL).toEqual({ '15m': '15', '1h': '60', '4h': '240', '1d': 'D', '1w': 'W' })
    for (const tf of TIMEFRAMES) {
      expect(JSON.parse(bybitLinear.subscribe!('BTCUSDT', tf)).args[0]).toBe(
        `kline.${BYBIT_INTERVAL[tf]}.BTCUSDT`,
      )
    }
  })

  it('parses a kline message', () => {
    expect(bybitLinear.parse(bybitMessage(), '1h', 'BTCUSDT')).toEqual({
      bar: {
        time: 1797811200,
        open: 100,
        high: 110.5,
        low: 99,
        close: 105,
        volume: 12.5,
        spike: false,
      },
      closed: false,
    })
    expect(bybitLinear.parse(bybitMessage({ confirm: true }), '1h', 'BTCUSDT')?.closed).toBe(true)
    const weekly = bybitMessage({}, { topic: 'kline.W.BTCUSDT' })
    expect(bybitLinear.parse(weekly, '1w', 'BTCUSDT')?.bar.time).toBe(1797811200)
  })

  it('takes the newest of several updates', () => {
    const message = bybitMessage()
    message.data.push({ ...message.data[0]!, close: '107' })
    expect(bybitLinear.parse(message, '1h', 'BTCUSDT')?.bar.close).toBe(107)
  })

  it('rejects the wrong topic, acks, pongs and non-finite numbers', () => {
    expect(
      bybitLinear.parse(bybitMessage({}, { topic: 'kline.240.BTCUSDT' }), '1h', 'BTCUSDT'),
    ).toBeNull()
    expect(
      bybitLinear.parse(bybitMessage({}, { topic: 'kline.60.ETHUSDT' }), '1h', 'BTCUSDT'),
    ).toBeNull()
    expect(bybitLinear.parse(bybitMessage({ close: 'NaN' }), '1h', 'BTCUSDT')).toBeNull()
    expect(bybitLinear.parse(bybitMessage({ low: null }), '1h', 'BTCUSDT')).toBeNull()
    expect(bybitLinear.parse(bybitMessage({ start: 'x' }), '1h', 'BTCUSDT')).toBeNull()
    expect(bybitLinear.parse(bybitMessage({ confirm: 'true' }), '1h', 'BTCUSDT')).toBeNull()
    expect(bybitLinear.parse(bybitMessage({}, { data: [] }), '1h', 'BTCUSDT')).toBeNull()
    expect(
      bybitLinear.parse({ success: true, ret_msg: 'pong', op: 'ping' }, '1h', 'BTCUSDT'),
    ).toBeNull()
    expect(
      bybitLinear.parse({ success: true, op: 'subscribe', conn_id: 'x' }, '1h', 'BTCUSDT'),
    ).toBeNull()
  })
})

describe('liveSourceFor', () => {
  it('maps Binance spot and the Bybit perpetual, and everything else to null', () => {
    expect(liveSourceFor({ venue: 'binance', kind: 'spot' })).toBe(binanceSpot)
    expect(liveSourceFor({ venue: 'bybit', kind: 'perp' })).toBe(bybitLinear)
    expect(liveSourceFor({ venue: 'bitstamp', kind: 'spot' })).toBeNull()
    expect(liveSourceFor({ venue: 'cme', kind: 'continuous' })).toBeNull()
    expect(liveSourceFor({ venue: 'binance', kind: 'perp' })).toBeNull()
  })
})
