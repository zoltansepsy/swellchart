import type { QueryClient } from '@tanstack/react-query'
import type { SupabaseClient } from '@supabase/supabase-js'

import { applyHealth } from '@/features/instruments/instruments'
import { inTray, isEventRow, parseHealth } from '@/features/live/events'
import { createInvalidationBatcher } from '@/features/live/invalidate'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import type { useLive } from '@/stores/live'

export type ChannelStatus = 'SUBSCRIBED' | 'TIMED_OUT' | 'CLOSED' | 'CHANNEL_ERROR'

export interface EventFeedDeps {
  /** Opens a channel on `event` inserts; returns the function that closes it. */
  openChannel: (
    onRow: (row: unknown) => void,
    onStatus: (status: ChannelStatus) => void,
  ) => () => void
  queryClient: QueryClient
  live: Pick<typeof useLive, 'getState'>
  batchMs?: number
  target?: Pick<Window, 'addEventListener' | 'removeEventListener'>
  doc?: Pick<Document, 'addEventListener' | 'removeEventListener' | 'visibilityState'>
}

/**
 * Feeds live events into the app: the tray, the feed status and query invalidation. Returns the
 * function that stops it. supabase-js rejoins a dropped channel by itself; this reacts to the
 * status it reports.
 */
export function startEventFeed(deps: EventFeedDeps): () => void {
  const { openChannel, queryClient, live } = deps
  const target = deps.target ?? window
  const doc = deps.doc ?? document
  const batcher = createInvalidationBatcher(queryClient, deps.batchMs)
  let everLive = false
  let stopping = false
  let close: () => void = () => {}

  const onRow = (value: unknown) => {
    if (!isEventRow(value)) return
    if (inTray(value)) live.getState().receive(value)
    const health = parseHealth(value)
    if (health) {
      queryClient.setQueryData<Instrument[]>(
        queryKeys.instruments,
        (list) => list && applyHealth(list, health),
      )
    }
    batcher.add(value.type)
  }

  const onStatus = (status: ChannelStatus) => {
    if (stopping) return
    const { setConnection } = live.getState()
    if (status === 'SUBSCRIBED') {
      if (everLive) {
        // Rejoined after a drop: whatever changed meanwhile is refetched (not /me: a failed
        // refetch of it would replace the whole app with an error card).
        // Nor queries that opted out (the chart's candle history: 50,000 bars on a phone).
        void queryClient.invalidateQueries({
          predicate: (q) => q.queryKey[0] !== 'me' && q.meta?.refetchOnRealtimeReconnect !== false,
        })
      } else {
        // A health change between the first read and the subscription must not be lost.
        void queryClient.invalidateQueries({ queryKey: queryKeys.instruments })
      }
      everLive = true
      setConnection('live')
    } else if (status === 'CHANNEL_ERROR' || status === 'TIMED_OUT') setConnection('reconnecting')
    else setConnection('offline')
  }

  // Statuses of a channel we already closed (and replaced) are ignored.
  let generation = 0
  const open = () => {
    const mine = ++generation
    close = openChannel(onRow, (status) => {
      if (mine === generation) onStatus(status)
    })
  }

  // A channel that never rejoins after sleep or a network change is opened again.
  const reopen = () => {
    if (stopping || live.getState().connection === 'live') return
    close()
    live.getState().setConnection('connecting')
    open()
  }
  const onVisible = () => {
    if (doc.visibilityState === 'visible') reopen()
  }

  live.getState().setConnection('connecting')
  open()
  target.addEventListener('online', reopen)
  doc.addEventListener('visibilitychange', onVisible)

  return () => {
    stopping = true
    batcher.cancel()
    close()
    target.removeEventListener('online', reopen)
    doc.removeEventListener('visibilitychange', onVisible)
    live.getState().setConnection('idle')
  }
}

let seq = 0

/** The real channel: inserts into `event`, filtered by row-level security on the server. */
export function openEventChannel(
  client: SupabaseClient,
  onRow: (row: unknown) => void,
  onStatus: (status: ChannelStatus) => void,
): () => void {
  const channel = client
    // A unique topic: StrictMode mounts twice and removeChannel is asynchronous.
    .channel(`event-feed-${++seq}`)
    .on('postgres_changes', { event: 'INSERT', schema: 'public', table: 'event' }, (message) =>
      onRow(message.new),
    )
    .subscribe((status) => onStatus(status as ChannelStatus))
  return () => void client.removeChannel(channel)
}
