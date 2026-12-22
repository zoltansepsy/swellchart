import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it } from 'vitest'

import { TF_SECONDS } from '@/features/chart/candles'
import { useReplayCandles } from '@/features/mtf/replay/useReplayCandles'
import { fixtureBars } from '@/test/candles'
import { fakeApi } from '@/test/fakeApi'
import { seedCandles } from '@/test/mtfFixtures'

const KEY = 'BTC@cme-continuous'
const bars = fixtureBars({ count: 400, tf: '4h' })

function setup(over?: { bars?: typeof bars }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  seedCandles(client, KEY, '4h', over?.bars ?? bars)
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}

describe('useReplayCandles', () => {
  it('returns the live state unchanged without a replay time', () => {
    const { wrapper } = setup()
    const { result } = renderHook(() => useReplayCandles(KEY, '4h', null, { live: false }), {
      wrapper,
    })
    expect(result.current.key).toBe(`${KEY}|4h`)
    expect(result.current.history.length).toBeGreaterThan(300)
    expect(result.current.hasOlder).toBe(false)
  })

  it('shows only bars that closed at or before T, under a replay key', () => {
    const { wrapper } = setup()
    const t = bars[300]!.time + TF_SECONDS['4h']
    const { result } = renderHook(() => useReplayCandles(KEY, '4h', t, { live: false }), {
      wrapper,
    })
    const shown = [...result.current.history, ...result.current.recent]
    expect(shown.at(-1)!.time).toBe(bars[300]!.time)
    expect(shown.every((b) => b.time + TF_SECONDS['4h'] <= t)).toBe(true)
    expect(result.current.key).toBe(`${KEY}|4h|replay`)
  })

  it('hides the bar still forming at T', () => {
    const { wrapper } = setup()
    const t = bars[300]!.time + TF_SECONDS['4h'] - 60 // one minute before the bar closes
    const { result } = renderHook(() => useReplayCandles(KEY, '4h', t, { live: false }), {
      wrapper,
    })
    const shown = [...result.current.history, ...result.current.recent]
    expect(shown.at(-1)!.time).toBe(bars[299]!.time)
  })

  it('appends a step forward and rebuilds the window on a step back', () => {
    const { wrapper } = setup()
    const at = (i: number) => bars[i]!.time + TF_SECONDS['4h']
    const { result, rerender } = renderHook(
      ({ t }) => useReplayCandles(KEY, '4h', t, { live: false }),
      { wrapper, initialProps: { t: at(300) } },
    )
    const first = result.current.history
    rerender({ t: at(301) })
    expect(result.current.history).toBe(first)
    expect(result.current.recent.at(-1)!.time).toBe(bars[301]!.time)
    rerender({ t: at(299) })
    expect(result.current.history).not.toBe(first)
    expect([...result.current.history, ...result.current.recent].at(-1)!.time).toBe(bars[299]!.time)
  })

  it('asks for the older page while fewer than 500 bars lie before T', async () => {
    const { client, wrapper } = setup()
    const key = ['candles', KEY, '4h', 'history']
    const oldest = new Date(bars.at(-200)!.time * 1000).toISOString()
    client.setQueryData(key, {
      pages: [{ bars: bars.slice(-200), hasMore: true, oldestTs: oldest }],
      pageParams: [{ end: null, limit: 1000 }],
    })
    const older = `GET /candles?${new URLSearchParams({ instrument: KEY, tf: '4h', limit: '5000', end: oldest })}`
    const calls = fakeApi({ [older]: [200, { candles: [], has_more: false }] })
    const t = bars.at(-1)!.time + TF_SECONDS['4h']
    renderHook(() => useReplayCandles(KEY, '4h', t, { live: false }), { wrapper })
    await waitFor(() => expect(calls.map((c) => c.path)).toContain(older.slice(4)))
  })

  it('does not ask while the live chart is shown', () => {
    const { client, wrapper } = setup()
    const key = ['candles', KEY, '4h', 'history']
    client.setQueryData(key, {
      pages: [{ bars: bars.slice(-200), hasMore: true, oldestTs: 'x' }],
      pageParams: [{ end: null, limit: 1000 }],
    })
    const calls = fakeApi({})
    renderHook(() => useReplayCandles(KEY, '4h', null, { live: false }), { wrapper })
    expect(calls).toHaveLength(0)
  })
})
