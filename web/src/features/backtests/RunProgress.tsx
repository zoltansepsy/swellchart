import { useState } from 'react'

import { ProgressBar } from '@/components/ProgressBar'
import { Button } from '@/components/ui/button'
import { CancelDialog } from '@/features/backtests/CancelDialog'
import { useNow } from '@/hooks/useNow'
import { countText, durationText, momentText, type Backtest, type Chunk } from '@/lib/backtests'

const STATUS_WORD: Record<Chunk['status'], string> = {
  pending: 'Waiting',
  running: 'Running',
  succeeded: 'Finished',
  failed: 'Failed',
}

export function YearList({ chunks, ended }: { chunks: Chunk[]; ended?: boolean }) {
  if (!chunks.length) return null
  return (
    <ul aria-label="Years" className="flex flex-col gap-2">
      {chunks.map((c) => (
        <li key={c.year} className="flex flex-col gap-1 rounded-lg border bg-card p-3 text-sm">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="price w-20 font-medium">Year {c.year}</span>
            <span className="w-20 text-muted-foreground">
              {ended && c.status === 'pending' ? 'Not run' : STATUS_WORD[c.status]}
            </span>
            <ProgressBar
              value={c.status === 'succeeded' ? 1 : c.progress}
              label={`${c.year} progress`}
              className="min-w-32 flex-1"
            />
            {c.status === 'succeeded' && c.finished_at && (
              <span className="text-xs text-muted-foreground">
                Finished {momentText(c.finished_at)}
              </span>
            )}
          </div>
          {c.error && <p className="text-xs break-words text-destructive">{c.error}</p>}
        </li>
      ))}
    </ul>
  )
}

/** The estimate kept with a queued run. */
function QueuedEstimate({ run }: { run: Backtest }) {
  if (run.estimated_seconds === null) return null
  return <p>It will take about {durationText(run.estimated_seconds)} once it starts.</p>
}

const HALF_HOUR = 30 * 60_000

/** A queued or running run: how far it is, and the way to cancel it. */
export function RunProgress({ run }: { run: Backtest }) {
  const now = useNow(60_000)
  const [cancelling, setCancelling] = useState(false)
  const done = run.chunks.filter((c) => c.status === 'succeeded').length
  const total = run.chunks_total || run.chunks.length
  const running = run.status === 'running'
  const since = run.started_at ? Math.max(0, now - Date.parse(run.started_at)) / 1000 : null
  const waited = Math.max(0, now - Date.parse(run.created_at))
  const late =
    running && since !== null && run.estimated_seconds !== null && since > run.estimated_seconds

  return (
    <div className="flex flex-col gap-3">
      {running ? (
        <>
          <ProgressBar value={run.progress} label={`Backtest ${run.id} progress`} />
          <p className="flex flex-wrap gap-x-4 text-sm text-muted-foreground">
            {total > 0 && (
              <span>
                {done} of {countText(total, 'year')} finished
              </span>
            )}
            {run.started_at && <span>Started {momentText(run.started_at)}</span>}
            {since !== null && <span>Running for {durationText(since)}</span>}
            {run.estimated_seconds !== null && (
              <span>Estimated {durationText(run.estimated_seconds)}</span>
            )}
          </p>
          {late && (
            <p className="text-sm text-muted-foreground">
              Longer than the estimate of {durationText(run.estimated_seconds!)}, which is only a
              rough figure.
            </p>
          )}
        </>
      ) : (
        <div className="flex flex-col gap-1 text-sm text-muted-foreground">
          {run.chunks.length > 0 && (
            <p>The run was interrupted and continues with the years that are left.</p>
          )}
          <p>{run.detail ?? 'The backtest service looks for queued runs every 5 minutes.'}</p>
          {!run.detail && run.chunks.length === 0 && waited > HALF_HOUR && (
            <p className="text-foreground">
              Still waiting after {durationText(waited / 1000)}. The backtest service may not be
              running: an admin can check it (README, Backtests).
            </p>
          )}
          <QueuedEstimate run={run} />
        </div>
      )}
      <YearList chunks={run.chunks} />
      {run.chunks.length > 0 && (
        <p className="text-xs text-muted-foreground">
          Each year is replayed on its own after a year of warm-up, several at a time.
        </p>
      )}
      <div>
        <Button variant="outline" onClick={() => setCancelling(true)}>
          Cancel backtest
        </Button>
      </div>
      <CancelDialog run={run} open={cancelling} onOpenChange={setCancelling} />
    </div>
  )
}
