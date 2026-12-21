import { QueryClient } from '@tanstack/react-query'

import { supabase } from '@/lib/supabase'

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 30_000, refetchOnWindowFocus: false },
  },
})

/**
 * Drops every cached response when a different user (or nobody) is signed in, so one user never
 * sees another's plans or settings on a shared browser. Returns the unsubscribe function.
 */
export function clearCacheOnUserChange(client: QueryClient = queryClient): () => void {
  let current: string | null | undefined
  const { data } = supabase.auth.onAuthStateChange((_event, session) => {
    const user = session?.user.id ?? null
    if (current !== undefined && user !== current) client.clear()
    current = user
  })
  return () => data.subscription.unsubscribe()
}
