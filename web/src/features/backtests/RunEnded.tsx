import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { YearList } from '@/features/backtests/RunProgress'
import { runAgainHref } from '@/features/backtests/startForm'
import { countText, type Backtest } from '@/lib/backtests'

/** A failed or cancelled run: what happened, and the way to try again. */
export function RunEnded({ run }: { run: Backtest }) {
  const failed = run.status === 'failed'
  const done = run.chunks.filter((c) => c.status === 'succeeded').length
  const total = run.chunks_total || run.chunks.length
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1 rounded-lg border bg-card p-3">
        <h2 className="text-base font-medium">
          {failed ? 'The backtest failed' : 'The backtest was cancelled'}
        </h2>
        {failed && run.error && <p className="text-sm break-words">{run.error}</p>}
        <p className="text-sm text-muted-foreground">
          {total > 0
            ? `${done} of ${countText(total, 'year')} had finished. A report needs every year, so there is none.`
            : 'It had not started, so there is no report.'}
        </p>
      </div>
      {failed && <YearList chunks={run.chunks} ended />}
      <div>
        <Button asChild variant="outline">
          <Link to={runAgainHref(run)}>Run again</Link>
        </Button>
      </div>
    </div>
  )
}
