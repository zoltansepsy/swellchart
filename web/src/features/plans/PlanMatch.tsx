import { Wallet } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useInstruments } from '@/features/instruments/instruments'
import { needsAnswer, useMatches } from '@/features/matches/queries'
import { isClosing, matchLine, matchTitle } from '@/features/matches/text'
import { useMatchReview } from '@/stores/matchReview'

/** The plan's trade at Bybit that waits for the member's answer. */
export function PlanMatch({ planId }: { planId: number }) {
  const instruments = useInstruments().data
  const match = useMatches().data?.matches.find((m) => m.plan_id === planId && needsAnswer(m))
  if (!match) return null
  const text =
    match.state === 'proposed'
      ? 'This Bybit trade looks like this plan.'
      : isClosing(match)
        ? 'This trade is closed at Bybit. Confirm its exit.'
        : 'More fills came in for this trade.'
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-lg border p-2 text-sm">
      <Wallet aria-hidden className="size-4 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1 basis-40">
        <p>{text}</p>
        <p className="price text-xs text-muted-foreground">{matchLine(match, instruments)}</p>
      </div>
      <Button
        size="sm"
        aria-label={`Review: ${matchTitle(match)}`}
        onClick={() => useMatchReview.getState().open(match)}
      >
        Review
      </Button>
    </div>
  )
}
