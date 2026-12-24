import { useId, type ReactNode } from 'react'

import { Button } from '@/components/ui/button'
import { useInstruments } from '@/features/instruments/instruments'
import { OldAccountNote } from '@/features/matches/OldAccountNote'
import { needsAnswer, useMatches } from '@/features/matches/queries'
import { matchLine, matchTitle, openedText } from '@/features/matches/text'
import type { Match } from '@/lib/matches'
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
  return (
    <>
      {waiting.length > 0 && (
        <section aria-labelledby={id} className="flex flex-col gap-2">
          <h2 id={id} className="text-sm font-medium">
            Trades to confirm
          </h2>
          <OldAccountNote stale={data.stale} />
          <ul className="flex flex-col divide-y rounded-lg border bg-card">
            {waiting.map((m) => (
              <Trade key={m.plan_id} match={m} action="Review" name={`Review: ${matchTitle(m)}`}>
                <p className="text-sm font-medium">{matchTitle(m)}</p>
                <p className="price text-sm">{matchLine(m, instruments)}</p>
                <p className="price text-xs text-muted-foreground">{openedText(m)}</p>
              </Trade>
            ))}
          </ul>
        </section>
      )}
      <WithoutPlan trades={data.none} />
    </>
  )
}

function Trade({
  match,
  action,
  name,
  children,
}: {
  match: Match
  action: string
  name: string
  children: ReactNode
}) {
  return (
    <li className="flex flex-wrap items-center gap-2 p-3">
      <div className="min-w-0 flex-1 basis-48">{children}</div>
      <Button
        size="sm"
        className="h-10 md:h-8"
        aria-label={name}
        onClick={() => useMatchReview.getState().open(match)}
      >
        {action}
      </Button>
    </li>
  )
}

/** The trades said to belong to no plan, so that a wrong answer can be corrected. */
function WithoutPlan({ trades }: { trades: Match[] }) {
  const instruments = useInstruments().data
  if (trades.length === 0) return null
  return (
    <details className="text-sm">
      <summary className="cursor-pointer py-1 font-medium">
        Trades without a plan ({trades.length})
      </summary>
      <ul className="mt-2 flex flex-col divide-y rounded-lg border bg-card">
        {trades.map((m) => (
          <Trade
            key={m.fills[0]?.exec_id ?? m.opened_at}
            match={m}
            action="Choose a plan"
            name={`Choose a plan: ${matchLine(m, instruments)}. ${openedText(m)}`}
          >
            <p className="price text-sm">{matchLine(m, instruments)}</p>
            <p className="price text-xs text-muted-foreground">{openedText(m)}</p>
          </Trade>
        ))}
      </ul>
    </details>
  )
}
