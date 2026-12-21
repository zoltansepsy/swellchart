import { QueryClient } from '@tanstack/react-query'

import { shouldRetry } from '@/lib/errors'
import { supabase } from '@/lib/supabase'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: shouldRetry },
  },
})

/**
 * Drops every cached response when a different user (or nobody) is signed in, so one user never
 * sees another's plans or settings on a shared browser. `onUserChange` clears the UI state
 * that came from that user's data too (selection, notification tray). Returns the unsubscribe function.
 */
export function clearCacheOnUserChange(
  client: QueryClient = queryClient,
  onUserChange: () => void = () => {},
): () => void {
  let current: string | null | undefined
  const { data } = supabase.auth.onAuthStateChange((_event, session) => {
    const user = session?.user.id ?? null
    if (current !== undefined && user !== current) {
      client.clear()
      onUserChange()
    }
    current = user
  })
  return () => data.subscription.unsubscribe()
}
