import { Loader2 } from 'lucide-react'
import { useRef } from 'react'

import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { useApplyFit } from '@/features/backtests/api'
import { CurveLine } from '@/features/backtests/calibration/CurveSetCard'
import { fitSample, testSentence, weightsVerdict } from '@/features/backtests/calibration/texts'
import { WorseWarning } from '@/features/backtests/calibration/TuningCard'
import { WeightsTable } from '@/features/backtests/calibration/WeightsTable'
import { errorMessage } from '@/features/settings/messages'
import { ApiError } from '@/lib/api'
import { dayText, rangeText } from '@/lib/backtests'
import type { Calibration, FitReport } from '@/lib/calibration'

export interface ApplyChoice {
  weights: boolean
  /** The calibration as it was when the dialog opened. */
  seen: Calibration
}

function sample(report: FitReport): string {
  const counts = fitSample(report.fitted_on, 'counts')
  const plans = fitSample(report.fitted_on, 'plans')
  return [
    counts !== null && `n ${counts.toLocaleString('en-US')} counts`,
    plans !== null && `n ${plans.toLocaleString('en-US')} plans`,
  ]
    .filter(Boolean)
    .join(', ')
}

function Body({ report, choice }: { report: FitReport; choice: ApplyChoice }) {
  const on = report.fitted_on
  const set = choice.weights ? report.rescored : report.replayed
  const tuning = report.tuning
  const verdict = tuning && weightsVerdict(tuning)
  return (
    <div className="flex flex-col gap-2">
      <p>
        Every member sees a measured figure with its sample size next to the relative likelihood of
        counts and plans.
      </p>
      <p>
        Fitted on: backtest #{on.run_id}, {rangeText(on.start, on.end)}, on what was resolved before
        2025 ({sample(report)}
        {choice.weights ? ', as replayed' : ''}).
      </p>
      <div className="flex flex-col gap-1">
        <p className="font-medium text-foreground">Test years:</p>
        {set?.curves.map((curve) => {
          const test = set.tests.find(
            (t) => t.basis === curve.basis && t.covers.join() === curve.covers.join(),
          )
          if (!test) return null
          const text = testSentence(test, curve)
          return (
            <div key={`${curve.basis}-${curve.covers.join()}`}>
              <CurveLine curve={curve} />
              {test.verdict === 'worse' ? <WorseWarning>{text}</WorseWarning> : <p>{text}</p>}
            </div>
          )
        })}
      </div>
      {choice.weights && tuning?.weights_tuned && (
        <>
          <p>The guideline weights change for everyone:</p>
          <WeightsTable
            from={tuning.weights_run}
            to={tuning.weights_tuned}
            fromLabel="Now"
            toLabel="Tuned"
          />
          {verdict &&
            (tuning.verdict === 'worse' ? (
              <WorseWarning>{verdict}</WorseWarning>
            ) : (
              <p>{verdict}</p>
            ))}
          <p>
            Counts are recalculated at each timeframe’s next bar close. Until then they show no
            measured figure.
          </p>
          <p>
            Rescored, not replayed: the stored counts were scored again with the new weights. A new
            backtest with these weights is the real check.
          </p>
        </>
      )}
      <p>
        {choice.seen.current
          ? `It replaces the calibration applied on ${dayText(choice.seen.current.applied_at)}.`
          : 'There is none in force now.'}
      </p>
      <p>You can undo it on the Calibration page.</p>
    </div>
  )
}

export function ApplyDialog({
  fitId,
  report,
  choice,
  onClose,
}: {
  fitId: number
  report: FitReport
  /** Null: closed. */
  choice: ApplyChoice | null
  onClose: () => void
}) {
  const apply = useApplyFit()
  const sent = useRef(false)
  // The calibration moved on: it has to be looked at again.
  const stale = apply.error instanceof ApiError && apply.error.status === 409

  const close = () => {
    if (apply.isPending) return
    apply.reset()
    sent.current = false
    onClose()
  }
  const confirm = () => {
    if (sent.current || !choice) return
    sent.current = true
    apply.mutate(
      {
        id: fitId,
        weights: choice.weights,
        expected_current: choice.seen.latest_change_id,
      },
      {
        onSuccess: () => {
          sent.current = false
          apply.reset()
          onClose()
        },
        onError: () => {
          sent.current = false
        },
      },
    )
  }

  return (
    <AlertDialog open={choice !== null} onOpenChange={(open) => !open && close()}>
      <AlertDialogContent className="max-h-[85dvh] overflow-y-auto data-[size=default]:sm:max-w-lg">
        <AlertDialogHeader>
          <AlertDialogTitle>Apply this calibration for every member?</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div>{choice && <Body report={report} choice={choice} />}</div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        {apply.isError && (
          <p role="alert" className="text-sm text-destructive">
            {errorMessage(apply.error)}
            {stale && ' Close this and look again.'}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={apply.isPending}>Cancel</AlertDialogCancel>
          <Button onClick={confirm} disabled={apply.isPending || stale}>
            {apply.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Apply for everyone
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
