import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { resetUserScopedState } from '@/app/userState'
import * as realtime from '@/features/live/realtime'
import { useRealtimeEvents } from '@/features/live/useRealtimeEvents'
import { events, resetStores } from '@/test/fixtures'
import { useLive } from '@/stores/live'
import { useCopilot } from '@/stores/copilot'
import { useJournalDrafts } from '@/stores/journalDrafts'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)

describe('openEventChannel', () => {
  it('listens to inserts into public.event, with no filter, and closes the channel', () => {
    const chain = { on: vi.fn(), subscribe: vi.fn() }
    chain.on.mockReturnValue(chain)
    chain.subscribe.mockReturnValue(chain)
    const client = { channel: vi.fn((_topic: string) => chain), removeChannel: vi.fn() }
    const onRow = vi.fn()
    const onStatus = vi.fn()

    const close = realtime.openEventChannel(client as never, onRow, onStatus)

    expect(client.channel).toHaveBeenCalledWith(expect.stringMatching(/^event-feed-\d+$/))
    expect(chain.on).toHaveBeenCalledWith(
      'postgres_changes',
      { event: 'INSERT', schema: 'public', table: 'event' },
      expect.any(Function),
    )
    // Row-level security decides what arrives; the client adds no filter of its own.
    expect(chain.on.mock.calls[0]![1]).not.toHaveProperty('filter')
    chain.on.mock.calls[0]![2]({ new: events[0] })
    expect(onRow).toHaveBeenCalledWith(events[0])
    chain.subscribe.mock.calls[0]![0]('SUBSCRIBED')
    expect(onStatus).toHaveBeenCalledWith('SUBSCRIBED')

    close()
    expect(client.removeChannel).toHaveBeenCalledWith(chain)
  })

  it('uses a new topic each time (StrictMode mounts twice)', () => {
    const chain = { on: vi.fn(), subscribe: vi.fn() }
    chain.on.mockReturnValue(chain)
    chain.subscribe.mockReturnValue(chain)
    const client = { channel: vi.fn((_topic: string) => chain), removeChannel: vi.fn() }
    realtime.openEventChannel(client as never, vi.fn(), vi.fn())
    realtime.openEventChannel(client as never, vi.fn(), vi.fn())
    expect(client.channel.mock.calls[0]![0]).not.toBe(client.channel.mock.calls[1]![0])
  })
})

describe('useRealtimeEvents', () => {
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={new QueryClient()}>{children}</QueryClientProvider>
  )

  it('subscribes per user, closes the feed on a user change and on unmount', () => {
    const stops: ReturnType<typeof vi.fn>[] = []
    const start = vi.spyOn(realtime, 'startEventFeed').mockImplementation(() => {
      const stop = vi.fn()
      stops.push(stop)
      return stop
    })
    const { rerender, unmount } = renderHook(({ id }) => useRealtimeEvents(id), {
      wrapper,
      initialProps: { id: undefined as string | undefined },
    })
    expect(start).not.toHaveBeenCalled()

    rerender({ id: 'user-a' })
    expect(start).toHaveBeenCalledTimes(1)
    expect(stops[0]).not.toHaveBeenCalled()

    rerender({ id: 'user-b' })
    expect(stops[0]).toHaveBeenCalledTimes(1)
    expect(start).toHaveBeenCalledTimes(2)

    unmount()
    expect(stops[1]).toHaveBeenCalledTimes(1)
    start.mockRestore()
  })
})

describe('resetUserScopedState', () => {
  it("drops the previous user's events, unread count, selection and open panels", () => {
    for (const row of events) useLive.getState().receive(row)
    useUi.getState().select({ kind: 'plan', id: 'plan-1' })
    useUi.getState().setScenarioOrder(['a'])
    useUi.getState().setCopilotOpen(true)
    useUi.getState().setPaletteOpen(true)
    useCopilot.getState().claim('user-a')
    useCopilot.getState().setDraft('new-1', { text: 'Mine' })
    useJournalDrafts.getState().start(101, 'note', 'proposed')

    resetUserScopedState()

    expect(useJournalDrafts.getState().drafts).toEqual({})
    expect(useCopilot.getState().owner).toBeNull()
    expect(useCopilot.getState().drafts).toEqual({})
    expect(sessionStorage.getItem('swellchart-copilot')).not.toContain('Mine')

    expect(useLive.getState()).toMatchObject({ events: [], unread: 0, connection: 'idle' })
    expect(useUi.getState()).toMatchObject({
      selection: null,
      scenarioOrder: [],
      scenarioImplicit: null,
      copilotOpen: false,
      paletteOpen: false,
      inspectorOpen: false,
    })
  })
})
