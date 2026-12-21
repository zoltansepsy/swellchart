import { beforeEach, describe, expect, it } from 'vitest'

import type { EventRow } from '@/features/live/events'
import { MAX_EVENTS, useLive } from '@/stores/live'

const row = (id: number): EventRow => ({
  id,
  ts: '2026-12-21T12:00:00Z',
  type: 'alert',
  ref_id: null,
  user_id: null,
  payload: {},
})
const get = () => useLive.getState()

beforeEach(() => get().reset())

describe('live store', () => {
  it('keeps events newest first, counts unread and ignores duplicates', () => {
    get().receive(row(2))
    get().receive(row(5))
    get().receive(row(3))
    get().receive(row(5))
    expect(get().events.map((e) => e.id)).toEqual([5, 3, 2])
    expect(get().unread).toBe(3)
  })

  it('caps the list', () => {
    for (let id = 1; id <= MAX_EVENTS + 10; id++) get().receive(row(id))
    expect(get().events).toHaveLength(MAX_EVENTS)
    expect(get().events[0]!.id).toBe(MAX_EVENTS + 10)
  })

  it('marks read and resets', () => {
    get().receive(row(1))
    get().markRead()
    expect(get().unread).toBe(0)
    expect(get().events).toHaveLength(1)
    get().setConnection('live')
    get().reset()
    expect(get()).toMatchObject({ connection: 'idle', events: [], unread: 0 })
  })

  it('tracks since when the connection was last not live', () => {
    get().setConnection('connecting', 1000)
    expect(get().disconnectedSince).toBe(1000)
    get().setConnection('reconnecting', 2000)
    expect(get().disconnectedSince).toBe(1000)
    get().setConnection('live', 3000)
    expect(get().disconnectedSince).toBeNull()
    get().setConnection('offline', 4000)
    expect(get().disconnectedSince).toBe(4000)
    get().setConnection('idle')
    expect(get().disconnectedSince).toBeNull()
  })
})
