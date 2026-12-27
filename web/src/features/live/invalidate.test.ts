import { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createInvalidationBatcher } from '@/features/live/invalidate'

beforeEach(() => vi.useFakeTimers())
afterEach(() => vi.useRealTimers())

describe('createInvalidationBatcher', () => {
  it('refreshes each root once after the delay', () => {
    const client = new QueryClient()
    const spy = vi.spyOn(client, 'invalidateQueries')
    const batcher = createInvalidationBatcher(client, 250)
    for (const type of ['scenario', 'scenario', 'scenario', 'gap', 'health'] as const) {
      batcher.add(type)
    }
    vi.advanceTimersByTime(249)
    expect(spy).not.toHaveBeenCalled()
    vi.advanceTimersByTime(1)
    const keys = spy.mock.calls.map(([filters]) => filters?.queryKey)
    // The first call is the predicate for the last close.
    keys.shift()
    expect(keys).toEqual([['scenarios'], ['analysis'], ['gaps'], ['instruments']])
  })

  it('a new wave count refreshes the last close, not the candle history', () => {
    const client = new QueryClient()
    const recent = ['candles', 'x', '1d', 'recent']
    const history = ['candles', 'x', '1d', 'history']
    client.setQueryData(recent, [])
    client.setQueryData(history, [])
    const batcher = createInvalidationBatcher(client, 250)
    batcher.add('scenario')
    vi.advanceTimersByTime(250)
    expect(client.getQueryState(recent)?.isInvalidated).toBe(true)
    expect(client.getQueryState(history)?.isInvalidated).toBe(false)
  })

  it('cancel stops the flush', () => {
    const client = new QueryClient()
    const spy = vi.spyOn(client, 'invalidateQueries')
    const batcher = createInvalidationBatcher(client, 250)
    batcher.add('plan')
    batcher.cancel()
    vi.advanceTimersByTime(1000)
    expect(spy).not.toHaveBeenCalled()
  })

  it('invalidates queries below a root and leaves other roots alone', () => {
    const client = new QueryClient()
    client.setQueryData(['gaps', { instrument: 'x' }], [])
    client.setQueryData(['plans'], [])
    const batcher = createInvalidationBatcher(client, 250)
    batcher.add('gap')
    vi.advanceTimersByTime(250)
    expect(client.getQueryState(['gaps', { instrument: 'x' }])?.isInvalidated).toBe(true)
    expect(client.getQueryState(['plans'])?.isInvalidated).toBe(false)
  })
})
