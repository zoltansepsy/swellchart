import { useId } from 'react'

import { Button } from '@/components/ui/button'
import { useInstruments } from '@/features/instruments/instruments'
import { OldAccountNote } from '@/features/matches/OldAccountNote'
import { needsAnswer, useMatches } from '@/features/matches/queries'
import { matchLine, matchTitle, openedText } from '@/features/matches/text'
import { useMatchReview } from '@/stores/matchReview'

/** The Bybit trades that wait for the member's answer. Nothing without any. */
export function TradesToConfirm() {
  const id = useId()
  const instruments = useInstruments().data
  const { data, isError, retry } = useMatches({ watch: true })
  if (!data) {
    if (!isError) return null
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <p>Your Bybit trades could not be checked.</p>
        <Button size="sm" variant="outline" onClick={retry}>
          Try again
        </Button>
      </div>
    )
  }
  const waiting = data.matches.filter(needsAnswer)
  if (waiting.length === 0) return null
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2">
      <h2 id={id} className="text-sm font-medium">
        Trades to confirm
      </h2>
      <OldAccountNote stale={data.stale} />
      <ul className="flex flex-col divide-y rounded-lg border bg-card">
        {waiting.map((m) => (
          <li key={m.plan_id} className="flex flex-wrap items-center gap-2 p-3">
            <div className="min-w-0 flex-1 basis-48">
              <p className="text-sm font-medium">{matchTitle(m)}</p>
              <p className="price text-sm">{matchLine(m, instruments)}</p>
              <p className="price text-xs text-muted-foreground">{openedText(m)}</p>
            </div>
            <Button
              size="sm"
              className="h-10 md:h-8"
              aria-label={`Review: ${matchTitle(m)}`}
              onClick={() => useMatchReview.getState().open(m)}
            >
              Review
            </Button>
          </li>
        ))}
      </ul>
    </section>
  )
}
