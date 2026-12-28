import { Loader2 } from 'lucide-react'
import { useId, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useFits, useStartFit } from '@/features/backtests/api'
import { FitRows } from '@/features/backtests/calibration/FitList'
import { errorMessage } from '@/features/settings/messages'
import { ApiError } from '@/lib/api'
import { dayText, type BacktestSummary } from '@/lib/backtests'
import { TEST_START } from '@/lib/calibration'

/** On a finished run's report: its fits, and the button that queues one (admins). */
export function FitOnRun({ run }: { run: BacktestSummary }) {
  const fits = useFits()
  const start = useStartFit()
  const [tune, setTune] = useState(true)
  const switchId = useId()
  const mine = fits.data?.filter((f) => f.backtest_id === run.id) ?? []
  // A run without scoring data cannot be tuned on: the curves can still be fitted.
  const noScoring =
    start.variables?.tune === true &&
    start.error instanceof ApiError &&
    start.error.status === 409 &&
    errorMessage(start.error).includes('scoring data')
  // Two clicks in one tick both see the button enabled.
  const sent = useRef(false)
  const fit = (withTuning: boolean) => {
    if (sent.current) return
    sent.current = true
    start.mutate(
      { backtest_id: run.id, tune: withTuning },
      { onSettled: () => (sent.current = false) },
    )
  }

  return (
    <section aria-labelledby="fit-heading" className="flex flex-col gap-2">
      <h2 id="fit-heading" className="text-base font-medium">
        Calibration
      </h2>
      {mine.length > 0 && <FitRows fits={mine} />}
      {run.start >= TEST_START ? (
        <p className="text-sm text-muted-foreground">
          This run starts on {dayText(run.start)}. Curves are fitted on what was resolved before
          2025, so there is nothing to fit on. Load 1m data from before 2025 and run a new backtest.
        </p>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">
            Works out how often counts and plans with a similar share of the ranking reached target
            1 in this run, and tests that on 2025 on. It takes minutes, changes nothing by itself,
            and waits while a backtest runs.
          </p>
          <div className="flex items-center gap-2">
            <Switch id={switchId} checked={tune} onCheckedChange={setTune} />
            <Label htmlFor={switchId}>Also tune the guideline weights</Label>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" disabled={start.isPending} onClick={() => fit(tune)}>
              {start.isPending && <Loader2 className="animate-spin" aria-hidden />}
              Fit a calibration
            </Button>
            {noScoring && (
              <Button variant="outline" disabled={start.isPending} onClick={() => fit(false)}>
                Fit without tuning
              </Button>
            )}
          </div>
          {start.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(start.error)}
            </p>
          )}
        </>
      )}
    </section>
  )
}
