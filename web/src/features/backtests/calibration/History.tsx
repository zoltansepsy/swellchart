import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { useCalibrationHistory } from '@/features/backtests/api'
import { weightChanges } from '@/features/backtests/calibration/texts'
import { momentText } from '@/lib/backtests'

export function History() {
  const query = useCalibrationHistory()
  return (
    <section aria-labelledby="history-heading" className="flex flex-col gap-2">
      <h2 id="history-heading" className="text-base font-medium">
        History
      </h2>
      <QueryStates
        query={query}
        label="history"
        skeleton={<ListSkeleton label="history" rows={2} />}
        compact
        empty={<p className="text-sm text-muted-foreground">Nothing has been applied yet.</p>}
      >
        {(changes) => (
          <ol aria-label="Changes" className="flex flex-col divide-y text-sm">
            {changes.map((c) => (
              <li key={c.id} className="flex flex-wrap gap-x-3 py-1.5">
                <span className="font-medium">{c.kind === 'applied' ? 'Applied' : 'Undone'}</span>
                <span>{momentText(c.applied_at)}</span>
                {c.applied_by && <span>by {c.applied_by}</span>}
                <span className="text-muted-foreground">
                  {c.fit_id === null ? 'no calibration' : `fit #${c.fit_id}`}
                  {c.method && `, ${c.method}`}
                  {weightChanges(c.weights_before, c.weights_after).length > 0 &&
                    ', weights changed'}
                </span>
              </li>
            ))}
          </ol>
        )}
      </QueryStates>
    </section>
  )
}
