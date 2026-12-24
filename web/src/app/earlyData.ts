import type { QueryClient } from '@tanstack/react-query'

import { meQuery } from '@/features/auth/me'
import { instrumentsQuery } from '@/features/instruments/instruments'
import { queryClient } from '@/lib/query'
import { supabase } from '@/lib/supabase'

/** supabase-js replaces a token this close to its end before using it (auth-js EXPIRY_MARGIN_MS). */
const REFRESH_MARGIN_MS = 90_000

/**
 * Asks for what the signed-in app needs first while React and the session check are still starting,
 * so the screens find the answers, or the requests on their way, under their own query keys. Only
 * with a stored session that the API will take as it is: anyone else causes no request.
 */
export function fetchEarly(client: QueryClient = queryClient, path = window.location.pathname) {
  if (path.startsWith('/sign-in') || !hasUsableSession()) return
  void client.prefetchQuery(meQuery)
  void client.prefetchQuery(instrumentsQuery)
}

/**
 * Read from storage itself: asking supabase-js would wait for, or start, a refresh. True for a
 * session that has passed the second factor and has not come to its refresh.
 */
function hasUsableSession(): boolean {
  try {
    const stored = localStorage.getItem(supabase.auth['storageKey'])
    if (!stored) return false
    const session = JSON.parse(stored) as { access_token: string; expires_at: number }
    if (!(session.expires_at * 1000 - Date.now() > REFRESH_MARGIN_MS)) return false
    const payload = session.access_token.split('.')[1]!.replace(/-/g, '+').replace(/_/g, '/')
    return (JSON.parse(atob(payload)) as { aal?: string }).aal === 'aal2'
  } catch {
    // No storage, or nothing that reads as a session: the screens ask when they mount.
    return false
  }
}
