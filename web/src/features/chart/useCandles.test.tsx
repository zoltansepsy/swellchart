import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useCandles } from '@/features/chart/useCandles'
import { api } from '@/lib/api'
import type { CandlePage } from '@/lib/market'
import { fixtureCandles } from '@/test/candles'

vi.mock('@/lib/api', () => ({ api: vi.fn() }))

const mocked = vi.mocked(api)
let client: QueryClient
const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={client}>{children}</QueryClientProvider>
)

function page(count: number, hasMore: boolean, end?: string): CandlePage {
  return {
    instrument: 'BTCUSDT@binance-spot',
    tf: '1d',
    candles: fixtureCandles({ count, tf: '1d', ...(end ? { end } : {}) }),
    has_more: hasMore,
  }
}

const urls = () => mocked.mock.calls.map((c) => String(c[0]))

beforeEach(() => {
  mocked.mockReset()
  client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
})

function respond(first: CandlePage, older?: CandlePage, recent?: CandlePage) {
  mocked.mockImplementation(async (path: string) => {
    if (path.includes('limit=200')) return recent ?? first
    if (path.includes('end=') && older) return older
    return first
  })
}

describe('useCandles', () => {
  it('loads the first page of 1000 without an end, then the recent bars', async () => {
    respond(page(10, true))
    const { result } = renderHook(() => useCandles('BTCUSDT@binance-spot', '1d', { live: true }), {
      wrapper,
    })
    expect(result.current.status).toBe('pending')
    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(urls()[0]).toContain('limit=1000')
    expect(urls()[0]).not.toContain('end=')
    await waitFor(() => expect(urls().some((u) => u.includes('limit=200'))).toBe(true))
    expect(result.current.history).toHaveLength(10)
    expect(result.current.hasOlder).toBe(true)
  })

  it('does not fetch the recent bars before the history', async () => {
    mocked.mockImplementation(() => new Promise(() => {}))
    renderHook(() => useCandles('x', '1d', { live: false }), { wrapper })
    await new Promise((r) => setTimeout(r, 20))
    expect(urls().filter((u) => u.includes('limit=200'))).toHaveLength(0)
  })

  it('loads older bars with end = the oldest ts_open and limit 5000', async () => {
    const first = page(10, true)
    respond(first, page(20, false, first.candles[0]!.ts_open))
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    act(() => result.current.loadOlder())
    await waitFor(() => expect(result.current.history).toHaveLength(30))
    const older = urls().find((u) => u.includes('limit=5000'))!
    expect(older).toContain(`end=${encodeURIComponent(first.candles[0]!.ts_open)}`)
    expect(result.current.hasOlder).toBe(false)
  })

  it('has no older bars when the API says so', async () => {
    respond(page(5, false))
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(result.current.hasOlder).toBe(false)
  })

  it('stops at exactly 50,000 bars by shortening the last page', async () => {
    // A server that honours `limit` and `end`, with an endless past.
    mocked.mockImplementation(async (path: string) => {
      const params = new URL(path, 'http://x').searchParams
      const limit = Number(params.get('limit'))
      const end = params.get('end') ?? '2026-12-21T00:00:00Z'
      return {
        instrument: 'x',
        tf: '1d',
        candles: fixtureCandles({ count: limit, tf: '1d', end }),
        has_more: true,
      }
    })
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    for (let i = 0; i < 9; i++) {
      await waitFor(() => expect(result.current.hasOlder).toBe(true))
      act(() => result.current.loadOlder())
      await waitFor(() => expect(result.current.loadingOlder).toBe(false))
    }
    // 1,000 + 9 × 5,000 = 46,000 loaded: one more page of 4,000, not 5,000.
    await waitFor(() => expect(result.current.hasOlder).toBe(true))
    act(() => result.current.loadOlder())
    await waitFor(() => expect(result.current.history).toHaveLength(50_000))
    expect(urls().filter((u) => u.includes('limit=4000'))).toHaveLength(1)
    expect(result.current.hasOlder).toBe(false)
  }, 60_000)

  it('ignores loadOlder while a page is loading', async () => {
    const first = page(10, true)
    let release: () => void = () => {}
    mocked.mockImplementation(async (path: string) => {
      if (path.includes('limit=5000')) {
        await new Promise<void>((r) => (release = r))
        return page(5, false)
      }
      return first
    })
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    act(() => result.current.loadOlder())
    await waitFor(() => expect(result.current.loadingOlder).toBe(true))
    act(() => result.current.loadOlder())
    act(() => result.current.loadOlder())
    expect(urls().filter((u) => u.includes('limit=5000'))).toHaveLength(1)
    release()
    await waitFor(() => expect(result.current.loadingOlder).toBe(false))
  })

  it('marks the history query to skip the realtime rejoin refetch', async () => {
    respond(page(3, false))
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    const query = client.getQueryCache().find({ queryKey: ['candles', 'x', '1d', 'history'] })
    expect(query?.meta).toEqual({ refetchOnRealtimeReconnect: false })
  })

  it('reloads the history from its first page when a hole opens', async () => {
    const first = page(10, true)
    const later = page(10, true, '2027-03-01T00:00:00Z')
    mocked.mockImplementation(async (path: string) => (path.includes('limit=200') ? later : first))
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    await waitFor(() =>
      expect(urls().filter((u) => u.includes('limit=1000')).length).toBeGreaterThanOrEqual(2),
    )
  })

  it('retries after an error', async () => {
    mocked.mockRejectedValueOnce(new Error('down'))
    respond(page(4, false))
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('error'))
    act(() => result.current.retry())
    await waitFor(() => expect(result.current.status).toBe('success'))
    expect(result.current.history).toHaveLength(4)
  })

  it('reports an older-page failure without dropping the chart', async () => {
    const first = page(6, true)
    mocked.mockImplementation(async (path: string) => {
      if (path.includes('limit=5000')) throw new Error('boom')
      return first
    })
    const { result } = renderHook(() => useCandles('x', '1d', { live: true }), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('success'))
    act(() => result.current.loadOlder())
    await waitFor(() => expect(result.current.olderError).not.toBeNull())
    expect(result.current.status).toBe('success')
    expect(result.current.history).toHaveLength(6)
  })
})
