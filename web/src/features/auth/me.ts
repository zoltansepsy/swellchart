import { queryOptions, useQuery } from '@tanstack/react-query'

import { api } from '@/lib/api'
import { queryKeys } from '@/lib/queryKeys'

/** The signed-in member, as GET /me returns it (spec: Users and access). */
export interface Me {
  user_id: string
  email: string | null
  display_name: string | null
  role: 'admin' | 'trader'
  /** True until the user replaces the one-time password their admin gave them. */
  must_change_password: boolean
  /** When the membership was made (an ISO time). Absent from older servers. */
  member_since?: string | null
}

export const meQueryKey = queryKeys.me

/** Also asked for before the app renders (app/earlyData). */
export const meQuery = queryOptions({
  queryKey: meQueryKey,
  queryFn: () => api<Me>('/me'),
  // A 403 (not a member) or 401 will not fix itself by retrying.
  retry: false,
  staleTime: Infinity,
})

export function useMe(enabled = true) {
  return useQuery({ ...meQuery, enabled })
}
