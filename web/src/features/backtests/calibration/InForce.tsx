import { TriangleAlert } from 'lucide-react'
import { useState } from 'react'

import { QueryStates } from '@/components/QueryStates'
import { CardSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useCalibration, useCalibrationHistory } from '@/features/backtests/api'
import { CurveLine, RescoredBadge } from '@/features/backtests/calibration/CurveSetCard'
import { fittedOnText, timeframesText } from '@/features/backtests/calibration/texts'
import { UndoDialog } from '@/features/backtests/calibration/UndoDialog'
import { momentText } from '@/lib/backtests'
import type { Applied, CalibrationChange } from '@/lib/calibration'

function Current({ current }: { current: Applied }) {
  return (
    <div className="flex flex-col gap-2">
      {!current.valid && (
        <div className="flex flex-col gap-1 rounded-lg border p-3">
          <p className="flex gap-2 text-sm font-medium">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            No longer valid, so no calibrated figure is shown.
          </p>
          <p className="text-sm">Changed since the run:</p>
          <ul className="list-disc pl-6 text-sm break-words">
            {current.stale_reasons.map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
          <p className="text-sm text-muted-foreground">
            Change it back, or run a new backtest and fit again.
          </p>
        </div>
      )}
      <p className="text-sm">
        Applied {momentText(current.applied_at)}
        {current.applied_by && ` by ${current.applied_by}`}{' '}
        {current.method === 'rescored' && <RescoredBadge />}
      </p>
      <p className="text-sm text-muted-foreground">{fittedOnText(current.fitted_on)}</p>
      {current.curves.map((curve) => (
        <div key={`${curve.basis}-${curve.covers.join()}`}>
          <CurveLine curve={curve} />
          {curve.pooled && (
            <p className="text-xs text-muted-foreground">
              Measured on {timeframesText(curve.timeframes)} together.
            </p>
          )}
        </div>
      ))}
      <p className="text-xs text-muted-foreground">
        A plan with a reward to risk below {current.fitted_on.min_reward_to_risk} has no figure.
      </p>
    </div>
  )
}

export function InForce() {
  const query = useCalibration()
  const history = useCalibrationHistory()
  const [undo, setUndo] = useState<{ history: CalibrationChange[]; openedAt: number } | null>(null)
  return (
    <section
      aria-labelledby="in-force-heading"
      className="flex flex-col gap-2 rounded-lg border bg-card p-3"
    >
      <h2 id="in-force-heading" className="text-base font-medium">
        In force
      </h2>
      <QueryStates
        query={query}
        label="calibration"
        skeleton={<CardSkeleton label="calibration" />}
        compact
      >
        {({ current, latest_change_id }) => (
          <>
            {current ? (
              <Current current={current} />
            ) : (
              <>
                <p className="text-sm">None. Members see only the share of the ranking.</p>
                <p className="text-sm text-muted-foreground">
                  To add measured figures, run a backtest that covers years before and after 2025,
                  fit a calibration on it, and apply it.
                </p>
              </>
            )}
            {latest_change_id !== null && (
              <div>
                <Button
                  variant="outline"
                  size="sm"
                  disabled={history.data?.[0]?.id !== latest_change_id}
                  onClick={() =>
                    history.data && setUndo({ history: history.data, openedAt: Date.now() })
                  }
                >
                  Undo the last change
                </Button>
              </div>
            )}
          </>
        )}
      </QueryStates>
      <UndoDialog
        history={undo?.history ?? null}
        openedAt={undo?.openedAt ?? 0}
        onClose={() => setUndo(null)}
      />
    </section>
  )
}
