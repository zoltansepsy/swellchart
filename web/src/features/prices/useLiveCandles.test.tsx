import { act, renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { openKlineStream } from '@/features/prices/klineSocket'
import { useLiveCandles } from '@/features/prices/useLiveCandles'
import type { Timeframe } from '@/lib/contract'
import { instruments } from '@/test/fixtures'

type Open = typeof openKlineStream
const [binance, bybit, , cme] = instruments as [
  (typeof instruments)[number],
  (typeof instruments)[number],
  (typeof instruments)[number],
  (typeof instruments)[number],
]

function setup() {
  const closes: ReturnType<typeof vi.fn>[] = []
  const calls: Parameters<Open>[0][] = []
  const open = vi.fn<Open>((opts) => {
    calls.push(opts)
    const close = vi.fn()
    closes.push(close)
    return close
  })
  return { open, calls, closes }
}

describe('useLiveCandles', () => {
  it('is unavailable for CME and does not open a stream', () => {
    const { open } = setup()
    const { result } = renderHook(() => useLiveCandles(cme, '1d', { open }))
    expect(result.current.status).toBe('unavailable')
    expect(open).not.toHaveBeenCalled()
  })

  it('opens Binance spot, and a kline reaches the store', () => {
    const { open, calls } = setup()
    const { result } = renderHook(() => useLiveCandles(binance, '1h', { open }))
    expect(calls[0]!.url).toBe('wss://data-stream.binance.vision/ws/btcusdt@kline_1h')
    expect(calls[0]!.subscribe).toBeUndefined()
    expect(result.current.status).toBe('connecting')
    act(() => calls[0]!.onStatus('live'))
    expect(result.current.status).toBe('live')
    const bar = { time: 5 as never, open: 1, high: 2, low: 1, close: 2, volume: 3, spike: false }
    act(() => calls[0]!.onKline({ bar, closed: false }))
    expect(result.current.store.getSnapshot().bars).toEqual([bar])
  })

  it('opens the Bybit perpetual with its subscribe message and heartbeat', () => {
    const { open, calls } = setup()
    renderHook(() => useLiveCandles(bybit, '1w', { open }))
    expect(calls[0]!.url).toBe('wss://stream.bybit.com/v5/public/linear')
    expect(JSON.parse(calls[0]!.subscribe!)).toEqual({
      op: 'subscribe',
      args: ['kline.W.BTCUSDT'],
    })
    expect(calls[0]!.heartbeat?.everyMs).toBe(20_000)
  })

  it('closes on unmount and on a timeframe change, and passes onResume through a ref', () => {
    const { open, calls, closes } = setup()
    const onResume = vi.fn()
    const { rerender, unmount } = renderHook(
      ({ tf }: { tf: Timeframe }) => useLiveCandles(binance, tf, { open, onResume }),
      { initialProps: { tf: '1h' as Timeframe } },
    )
    calls[0]!.onResume?.()
    expect(onResume).toHaveBeenCalledTimes(1)
    rerender({ tf: '4h' })
    expect(closes[0]).toHaveBeenCalled()
    expect(open).toHaveBeenCalledTimes(2)
    unmount()
    expect(closes[1]).toHaveBeenCalled()
  })
})
