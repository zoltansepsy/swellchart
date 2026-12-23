import { Link } from 'react-router'

import { ProgressBar } from '@/components/ProgressBar'
import { RunStatusBadge } from '@/features/backtests/RunStatusBadge'
import { countText, momentText, rangeText, type BacktestSummary } from '@/lib/backtests'

/** What a run is doing, in a line. */
function RunLine({ run }: { run: BacktestSummary }) {
  const years = `${run.chunks_done} of ${countText(run.chunks_total, 'year')}`
  switch (run.status) {
    case 'queued':
      return <span>waiting</span>
    case 'running':
      return (
        <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <ProgressBar
            value={run.progress}
            label={`Backtest ${run.id} progress`}
            className="w-40"
          />
          {run.chunks_total > 0 && <span>{years}</span>}
        </span>
      )
    case 'succeeded':
      return <span>Finished {run.finished_at ? momentText(run.finished_at) : ''}</span>
    case 'failed':
      return <span>Failed{run.chunks_total > 0 ? ` after ${years}` : ''}</span>
    case 'cancelled':
      return <span>Cancelled</span>
  }
}

export function RunList({ runs }: { runs: BacktestSummary[] }) {
  return (
    <ul aria-label="Your backtests" className="flex flex-col gap-2">
      {runs.map((run) => (
        <li
          key={run.id}
          className="relative flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border bg-card p-3"
        >
          <Link
            to={`/backtests/${run.id}`}
            className="price rounded-sm font-medium outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-3 focus-visible:after:ring-ring/50"
          >
            <span className="sr-only">Backtest </span>#{run.id}
          </Link>
          <span className="text-sm">{rangeText(run.start, run.end)}</span>
          <RunStatusBadge status={run.status} />
          <span className="basis-full text-xs text-muted-foreground md:ml-auto md:basis-auto">
            <RunLine run={run} />
          </span>
        </li>
      ))}
    </ul>
  )
}
