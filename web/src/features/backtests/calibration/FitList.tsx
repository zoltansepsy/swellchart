import { Link } from 'react-router'

import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { useFits } from '@/features/backtests/api'
import { FIT_STATUS } from '@/features/backtests/calibration/texts'
import { momentText } from '@/lib/backtests'
import type { Fit } from '@/lib/calibration'

export function FitRows({ fits }: { fits: Fit[] }) {
  return (
    <ul aria-label="Fits" className="flex flex-col gap-2">
      {fits.map((fit) => (
        <li key={fit.id} className="relative flex flex-col gap-0.5 rounded-lg border bg-card p-3">
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
            <Link
              to={`/backtests/calibration/${fit.id}`}
              className="rounded-sm font-medium outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-3 focus-visible:after:ring-ring/50"
            >
              Fit #{fit.id} on backtest #{fit.backtest_id}
            </Link>
            <span>{FIT_STATUS[fit.status]}</span>
            <span className="text-muted-foreground">
              {fit.tune ? 'with weights' : 'without weights'}
            </span>
            <span className="text-xs text-muted-foreground">{momentText(fit.created_at)}</span>
          </p>
          {fit.detail && <p className="text-xs text-muted-foreground">{fit.detail}</p>}
          {fit.error && <p className="text-xs break-words text-destructive">{fit.error}</p>}
        </li>
      ))}
    </ul>
  )
}

export function FitList() {
  const query = useFits()
  return (
    <section aria-labelledby="fits-heading" className="flex flex-col gap-2">
      <h2 id="fits-heading" className="text-base font-medium">
        Fits
      </h2>
      <QueryStates
        query={query}
        label="fits"
        skeleton={<ListSkeleton label="fits" rows={2} />}
        compact
        empty={
          <p className="text-sm text-muted-foreground">
            None yet. Fit a calibration from a finished backtest’s report.
          </p>
        }
      >
        {(fits) => <FitRows fits={fits} />}
      </QueryStates>
    </section>
  )
}
