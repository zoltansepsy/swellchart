import { create } from 'zustand'

import type { EventRow } from '@/features/live/events'

export type ConnectionStatus = 'idle' | 'connecting' | 'live' | 'reconnecting' | 'offline'

export const MAX_EVENTS = 50

interface LiveState {
  connection: ConnectionStatus
  /** ms timestamp since the connection was last not live; null while live or idle. */
  disconnectedSince: number | null
  /** This session's Realtime events, newest first, at most MAX_EVENTS. */
  events: readonly EventRow[]
  unread: number
  setConnection: (status: ConnectionStatus, now?: number) => void
  receive: (row: EventRow) => void
  markRead: () => void
  reset: () => void
}

const initial = {
  connection: 'idle' as ConnectionStatus,
  disconnectedSince: null,
  events: [] as readonly EventRow[],
  unread: 0,
}

/** Live-event state. Not saved: it belongs to this session and this user. */
export const useLive = create<LiveState>()((set) => ({
  ...initial,
  setConnection: (connection, now = Date.now()) =>
    set((s) => ({
      connection,
      disconnectedSince:
        connection === 'live' || connection === 'idle' ? null : (s.disconnectedSince ?? now),
    })),
  receive: (row) =>
    set((s) => {
      if (s.events.some((e) => e.id === row.id)) return s
      const events = [row, ...s.events].sort((a, b) => b.id - a.id).slice(0, MAX_EVENTS)
      return { events, unread: s.unread + 1 }
    }),
  markRead: () => set({ unread: 0 }),
  reset: () => set({ ...initial }),
}))
