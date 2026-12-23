import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { startEventFeed, type ChannelStatus } from '@/features/live/realtime'
import { events, instruments } from '@/test/fixtures'
import { queryKeys } from '@/lib/queryKeys'
import type { Instrument } from '@/lib/market'
import { useLive } from '@/stores/live'

beforeEach(() => {
  vi.useFakeTimers()
  useLive.getState().reset()
})
afterEach(() => vi.useRealTimers())

function setup() {
  const queryClient = new QueryClient()
  queryClient.setQueryData(queryKeys.instruments, instruments)
  queryClient.setQueryData(queryKeys.me, { user_id: 'u' })
  queryClient.setQueryData(queryKeys.plans, [])
  const channels: {
    onRow: (r: unknown) => void
    onStatus: (s: ChannelStatus) => void
    close: ReturnType<typeof vi.fn>
  }[] = []
  const openChannel = vi.fn((onRow, onStatus) => {
    const close = vi.fn()
    channels.push({ onRow, onStatus, close })
    return close
  })
  const listeners = new Map<string, () => void>()
  const target = {
    addEventListener: vi.fn((type: string, fn: () => void) => listeners.set(type, fn)),
    removeEventListener: vi.fn(),
  }
  const doc = { ...target, visibilityState: 'visible' as DocumentVisibilityState }
  const stop = startEventFeed({ openChannel, queryClient, live: useLive, target, doc })
  const state = () => useLive.getState()
  return { queryClient, channels, openChannel, listeners, target, doc, stop, state }
}

describe('startEventFeed', () => {
  it('connects, goes live and refetches the instruments once', () => {
    const { queryClient, channels, state } = setup()
    const spy = vi.spyOn(queryClient, 'invalidateQueries')
    expect(state().connection).toBe('connecting')
    channels[0]!.onStatus('SUBSCRIBED')
    expect(state().connection).toBe('live')
    expect(spy).toHaveBeenCalledWith({ queryKey: queryKeys.instruments })
  })

  it('stores a row and batches the invalidation', () => {
    const { queryClient, channels, state } = setup()
    const spy = vi.spyOn(queryClient, 'invalidateQueries')
    channels[0]!.onRow(events[2])
    expect(state().events).toHaveLength(1)
    expect(state().unread).toBe(1)
    expect(spy).not.toHaveBeenCalled()
    vi.advanceTimersByTime(250)
    expect(spy).toHaveBeenCalledWith({ queryKey: queryKeys.plans })
  })

  it('refreshes the Bybit account for an account event and leaves it out of the tray', () => {
    const { queryClient, channels, state } = setup()
    const spy = vi.spyOn(queryClient, 'invalidateQueries')
    channels[0]!.onRow({
      id: 9,
      ts: '2026-12-21T14:00:00Z',
      type: 'account',
      ref_id: null,
      user_id: 'u',
      payload: { kind: 'execution', count: 1 },
    })
    expect(state().events).toHaveLength(0)
    expect(state().unread).toBe(0)
    vi.advanceTimersByTime(250)
    expect(spy).toHaveBeenCalledWith({ queryKey: queryKeys.account })
  })

  it('patches the cached feed status at once for a health event', () => {
    const { queryClient, channels } = setup()
    const cached = () =>
      queryClient
        .getQueryData<Instrument[]>(queryKeys.instruments)!
        .find((i) => i.key === 'BTC@cme-continuous')!
    channels[0]!.onRow(events[3])
    expect(cached()).toMatchObject({
      feed_status: 'stale',
      last_bar_close: '2026-12-21T13:58:00Z',
    })
    channels[0]!.onRow({
      ...events[3],
      id: 9,
      payload: {
        kind: 'feed',
        instrument: 'BTC@cme-continuous',
        status: 'live',
        last_bar_close: '2026-12-21T14:30:00Z',
        since: null,
      },
    })
    expect(cached().feed_status).toBe('live')
  })

  it('keeps a long run out of the tray but refreshes its pages', () => {
    const { queryClient, channels, state } = setup()
    const spy = vi.spyOn(queryClient, 'invalidateQueries')
    for (let i = 0; i < 200; i++) {
      channels[0]!.onRow({
        id: 100 + i,
        ts: '2026-12-21T14:00:00Z',
        type: 'backtest',
        ref_id: '7',
        user_id: 'u',
        payload: { kind: 'progress', run_id: 7, year: 2024 },
      })
    }
    expect(state().events).toEqual([])
    expect(state().unread).toBe(0)
    vi.advanceTimersByTime(250)
    expect(spy).toHaveBeenCalledWith({ queryKey: ['backtests', 'list'] })
    expect(spy).toHaveBeenCalledWith({ queryKey: ['backtests', 'run'] })
  })

  it('ignores a row that is not an event', () => {
    const { channels, state } = setup()
    channels[0]!.onRow({ id: 1, type: 'mystery' })
    channels[0]!.onRow(null)
    expect(state().events).toHaveLength(0)
  })

  it('shows reconnecting after an error and refetches everything but /me on rejoin', () => {
    const { queryClient, channels, state } = setup()
    channels[0]!.onStatus('SUBSCRIBED')
    channels[0]!.onStatus('CHANNEL_ERROR')
    expect(state().connection).toBe('reconnecting')
    expect(state().disconnectedSince).not.toBeNull()
    channels[0]!.onStatus('SUBSCRIBED')
    expect(state().connection).toBe('live')
    expect(queryClient.getQueryState(queryKeys.plans)?.isInvalidated).toBe(true)
    expect(queryClient.getQueryState(queryKeys.me)?.isInvalidated).toBe(false)
  })

  it('does not refetch queries that opted out of the rejoin refetch', () => {
    const { queryClient, channels } = setup()
    const history = [...queryKeys.candles, 'BTC', '1d', 'history']
    queryClient
      .getQueryCache()
      .build(queryClient, { queryKey: history, meta: { refetchOnRealtimeReconnect: false } })
      .setData({ pages: [] })
    channels[0]!.onStatus('SUBSCRIBED')
    channels[0]!.onStatus('CHANNEL_ERROR')
    channels[0]!.onStatus('SUBSCRIBED')
    expect(queryClient.getQueryState(history)?.isInvalidated).toBe(false)
    expect(queryClient.getQueryState(queryKeys.plans)?.isInvalidated).toBe(true)
  })

  it('shows offline when the channel closes and reopens when the browser is back online', () => {
    const { channels, openChannel, listeners, state } = setup()
    channels[0]!.onStatus('SUBSCRIBED')
    channels[0]!.onStatus('TIMED_OUT')
    channels[0]!.onStatus('CLOSED')
    expect(state().connection).toBe('offline')
    listeners.get('online')!()
    expect(channels[0]!.close).toHaveBeenCalled()
    expect(openChannel).toHaveBeenCalledTimes(2)
    expect(state().connection).toBe('connecting')
    // A late status from the replaced channel is ignored.
    channels[0]!.onStatus('CLOSED')
    expect(state().connection).toBe('connecting')
    channels[1]!.onStatus('SUBSCRIBED')
    expect(state().connection).toBe('live')
  })

  it('does not reopen a live channel', () => {
    const { channels, openChannel, listeners } = setup()
    channels[0]!.onStatus('SUBSCRIBED')
    listeners.get('visibilitychange')!()
    expect(openChannel).toHaveBeenCalledTimes(1)
  })

  it('stops cleanly', () => {
    const { channels, target, doc, stop, state, queryClient } = setup()
    const spy = vi.spyOn(queryClient, 'invalidateQueries')
    channels[0]!.onRow(events[2])
    stop()
    expect(channels[0]!.close).toHaveBeenCalled()
    expect(target.removeEventListener).toHaveBeenCalledWith('online', expect.any(Function))
    expect(doc.removeEventListener).toHaveBeenCalledWith('visibilitychange', expect.any(Function))
    expect(state().connection).toBe('idle')
    channels[0]!.onStatus('CLOSED')
    expect(state().connection).toBe('idle')
    vi.advanceTimersByTime(1000)
    expect(spy).not.toHaveBeenCalled()
  })
})
