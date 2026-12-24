import { lazy, Suspense, useState } from 'react'

import { useReturnFocus } from '@/hooks/useReturnFocus'
import type { Match } from '@/lib/matches'
import { useMatchReview } from '@/stores/matchReview'

const MatchDialog = lazy(() => import('@/features/matches/review/MatchDialog'))

/** The one match dialog, opened from anywhere through the store. Loaded on first use. */
export function MatchDialogHost() {
  const match = useMatchReview((s) => s.match)
  const close = useMatchReview((s) => s.close)
  const returnFocus = useReturnFocus(match !== null)
  // The last match stays while the closing animation runs; each one starts the dialog anew.
  const [last, setLast] = useState<{ match: Match; opening: number } | null>(null)
  if (match && last?.match !== match) {
    setLast({ match, opening: (last?.opening ?? 0) + 1 })
  }
  if (!last) return null
  return (
    <Suspense fallback={null}>
      <MatchDialog
        open={match !== null}
        match={last.match}
        opening={last.opening}
        onClose={close}
        onCloseAutoFocus={returnFocus}
      />
    </Suspense>
  )
}
