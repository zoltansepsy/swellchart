import type { QueryClient } from '@tanstack/react-query'

import { EVENT_INVALIDATES, type EventType } from '@/features/live/events'

/**
 * Collects event types for `delayMs` and then refreshes each affected query root once, so a burst
 * of bar-close events refetches once instead of once per event.
 */
export function createInvalidationBatcher(queryClient: QueryClient, delayMs = 250) {
  const pending = new Set<EventType>()
  let timer: ReturnType<typeof setTimeout> | undefined

  function flush() {
    clearTimeout(timer)
    timer = undefined
    const roots = new Map<string, readonly unknown[]>()
    for (const type of pending) {
      for (const key of EVENT_INVALIDATES[type]) roots.set(JSON.stringify(key), key)
    }
    // A count is read against the last close, so a new one refreshes it (not the chart's history).
    if (pending.has('scenario'))
      void queryClient.invalidateQueries({
        predicate: (q) => q.queryKey[0] === 'candles' && q.queryKey[3] === 'recent',
      })
    pending.clear()
    for (const queryKey of roots.values()) void queryClient.invalidateQueries({ queryKey })
  }

  return {
    add(type: EventType) {
      if (EVENT_INVALIDATES[type].length === 0) return
      pending.add(type)
      timer ??= setTimeout(flush, delayMs)
    },
    flush,
    cancel() {
      clearTimeout(timer)
      timer = undefined
      pending.clear()
    },
  }
}
