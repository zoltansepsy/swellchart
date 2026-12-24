import { lazy, Suspense, useState } from 'react'

import { useReturnFocus } from '@/hooks/useReturnFocus'
import type { Match } from '@/lib/matches'
import { useMatchReview } from '@/stores/matchReview'

const MatchDialog = lazy(() => import('@/features/matches/review/MatchDialog'))

/** A sheet or drawer the dialog was opened over: it is where the focus belongs afterwards. */
const UNDERNEATH =
  '[data-bottom-sheet][data-state=open], [data-slot=sheet-content][data-state=open]'

/** The one match dialog, opened from anywhere through the store. Loaded on first use. */
export function MatchDialogHost() {
  const match = useMatchReview((s) => s.match)
  const close = useMatchReview((s) => s.close)
  const returnFocus = useReturnFocus(match !== null, UNDERNEATH)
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
