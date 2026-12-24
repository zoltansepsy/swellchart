import { useMutation, useQueryClient } from '@tanstack/react-query'

import { accountKeys, signedIn } from '@/features/account/queries'
import { matchKeys } from '@/features/matches/queries'
import { storePlan } from '@/features/plans/api'
import { postMatch, type MatchChanged, type Match, type MatchIn, type Matches } from '@/lib/matches'
import { queryKeys } from '@/lib/queryKeys'
import { withSaved } from './draft'

export interface Send {
  body: MatchIn
  /** The match as the member will have stored it. */
  saved: Match
}

export function useSetMatch() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ body }: Send): Promise<MatchChanged> => postMatch(body),
    // Offline it fails at once, rather than wait and send later.
    networkMode: 'always',
    gcTime: 0,
    onMutate: () => ({ user: signedIn(client) }),
    onSuccess: async ({ plan, left }, { saved }, context) => {
      // Someone else is signed in by now: this answer is not theirs.
      if (signedIn(client) !== context.user) return
      if (plan) storePlan(client, plan)
      if (left) storePlan(client, left)
      await client.cancelQueries({ queryKey: matchKeys.list })
      client.setQueryData<Matches>(
        matchKeys.list,
        (held) => held && { ...held, matches: withSaved(held.matches, saved, left?.id ?? null) },
      )
      void client.invalidateQueries({ queryKey: queryKeys.matches })
      // Older pages keep the fills' old plan.
      void client.resetQueries({ queryKey: accountKeys.fills })
    },
    onError: (_, __, context) => {
      if (signedIn(client) !== context?.user) return
      void client.invalidateQueries({ queryKey: queryKeys.matches })
      void client.invalidateQueries({ queryKey: queryKeys.plans })
    },
  })
}
