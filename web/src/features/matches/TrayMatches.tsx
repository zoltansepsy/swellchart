import { Wallet } from 'lucide-react'
import { useId } from 'react'
import { Link } from 'react-router'

import { matchLine, matchTitle } from '@/features/matches/text'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import type { Match } from '@/lib/matches'

/** More are on the Plans screen. */
const ROWS = 3
const ROW = 'flex w-full items-start gap-2 px-3 py-2 text-left outline-none'
const HOVER = 'hover:bg-accent focus-visible:bg-accent'

interface Props {
  /** Those that need an answer, not empty. */
  matches: readonly Match[]
  instruments: readonly Instrument[] | undefined
  onOpen: (match: Match) => void
  onNavigate: () => void
}

export function TrayMatches({ matches, instruments, onOpen, onNavigate }: Props) {
  const id = useId()
  return (
    <section aria-labelledby={id} className="border-b">
      <h3 id={id} className="px-3 pt-2 text-xs font-medium text-muted-foreground">
        Trades to confirm
      </h3>
      <ul className="divide-y">
        {matches.slice(0, ROWS).map((m) => (
          <li key={m.plan_id}>
            <button type="button" className={`${ROW} ${HOVER}`} onClick={() => onOpen(m)}>
              <Wallet className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-sm">{matchTitle(m)}</span>
                <span className="price text-xs text-muted-foreground">
                  {matchLine(m, instruments)}
                </span>
              </span>
              <time dateTime={m.opened_at} className="price text-xs text-muted-foreground">
                {formatClock(m.opened_at)}
              </time>
            </button>
          </li>
        ))}
      </ul>
      {matches.length > ROWS && (
        <Link
          to="/plans"
          className={`block px-3 py-2 text-sm underline ${HOVER}`}
          onClick={onNavigate}
        >
          All {matches.length} on the Plans screen
        </Link>
      )}
    </section>
  )
}
