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
import { useApplyFit, useWeightsInForce } from '@/features/backtests/api'
import { CurveLine } from '@/features/backtests/calibration/CurveSetCard'
import {
  BASIS_NAMES,
  fitSample,
  testSentence,
  weightsVerdict,
  weightChanges,
} from '@/features/backtests/calibration/texts'
import { WorseWarning } from '@/features/backtests/calibration/TuningCard'
import { WeightsTable } from '@/features/backtests/calibration/WeightsTable'
import { errorMessage } from '@/features/settings/messages'
import { useReturnFocus } from '@/hooks/useReturnFocus'
import { ApiError } from '@/lib/api'
import { localDayText, rangeText } from '@/lib/backtests'
import type { Calibration, CalibrationBasis, CurveSet, FitReport, Weights } from '@/lib/calibration'

export interface ApplyChoice {
  weights: boolean
  /** The calibration as it was when the dialog opened. */
  seen: Calibration
  /** When the dialog opened, in milliseconds. */
  openedAt: number
}

const BASES: readonly CalibrationBasis[] = ['counts', 'plans']

/** The bases the applied set has a curve for: only they get a figure. */
const served = (set: CurveSet | null) =>
  BASES.filter((basis) => set?.curves.some((c) => c.basis === basis))

function sample(report: FitReport, bases: readonly CalibrationBasis[]): string {
  return bases
    .flatMap((basis) => {
      const n = fitSample(report.fitted_on, basis)
      return n === null ? [] : [`${n.toLocaleString('en-US')} ${basis}`]
    })
    .join(', ')
}

interface WeightsInForce {
  weights: Weights | undefined
  failed: boolean
  retry: () => void
}

/** What applying the tuned weights does to the ones in force now. */
function WeightChanges({ now, tuned }: { now: WeightsInForce; tuned: Weights }) {
  if (now.failed) {
    return (
      <div role="alert" className="flex flex-wrap items-center gap-2 text-destructive">
        <p>The guideline weights in force could not be read, so this cannot be applied.</p>
        <Button variant="outline" size="sm" onClick={now.retry}>
          Try again
        </Button>
      </div>
    )
  }
  if (!now.weights) return <p role="status">Reading the guideline weights in force…</p>
  if (weightChanges(now.weights, tuned).length === 0) {
    return <p>The tuned weights are already in force: no weight changes.</p>
  }
  return (
    <>
      <p>The guideline weights change for everyone:</p>
      <WeightsTable from={now.weights} to={tuned} fromLabel="Now" toLabel="Tuned" />
      <p>
        Counts are recalculated at each candle length’s next candle close. Until then they show no
        measured figure.
      </p>
    </>
  )
}

function Body({
  report,
  choice,
  now,
}: {
  report: FitReport
  choice: ApplyChoice
  now: WeightsInForce
}) {
  const on = report.fitted_on
  const set = choice.weights ? report.rescored : report.replayed
  const bases = served(set)
  const without = BASES.filter((basis) => !bases.includes(basis))
  const tuning = report.tuning
  const verdict = tuning && weightsVerdict(tuning)
  return (
    <div className="flex flex-col gap-2">
      {/* First: what changes for everyone must not start below the fold. */}
      {choice.weights && tuning?.weights_tuned && (
        <>
          <WeightChanges now={now} tuned={tuning.weights_tuned} />
          {verdict &&
            (tuning.verdict === 'worse' ? (
              <WorseWarning>{verdict}</WorseWarning>
            ) : (
              <p>{verdict}</p>
            ))}
          <p>
            Rescored, not replayed: the stored counts were scored again with the new weights. A new
            backtest with these weights is the real check.
          </p>
        </>
      )}
      <p>
        Every member sees a measured figure with its sample size next to the share of the ranking of{' '}
        {bases.join(' and ')}.
      </p>
      {without.map((basis) => (
        <p key={basis}>
          {BASIS_NAMES[basis]} get no figure. {set?.missing[basis]}
        </p>
      ))}
      <p>
        Fitted on: backtest #{on.run_id}, {rangeText(on.start, on.end)}, on what was resolved before
        2025 ({sample(report, bases)}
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
      <p>
        {choice.seen.current
          ? `It replaces the calibration applied on ${localDayText(choice.seen.current.applied_at)}.`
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
  const now = useWeightsInForce(choice?.weights ? choice.openedAt : null)
  const unread = choice?.weights === true && !now.weights
  const sent = useRef(false)
  const returnFocus = useReturnFocus(choice !== null)
  // The calibration moved on: it has to be looked at again.
  const stale = apply.error instanceof ApiError && apply.error.status === 409

  const close = () => {
    if (apply.isPending) return
    apply.reset()
    sent.current = false
    onClose()
  }
  const confirm = () => {
    if (sent.current || !choice || unread) return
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
      <AlertDialogContent
        className="max-h-[85dvh] grid-rows-[minmax(0,1fr)] data-[size=default]:sm:max-w-lg"
        onCloseAutoFocus={returnFocus}
      >
        {/* Scrolls by itself, so the buttons below stay in sight. */}
        <AlertDialogHeader className="scroll-shadow min-h-0 overflow-y-auto" tabIndex={0}>
          <AlertDialogTitle>Apply this calibration for every member?</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div>{choice && <Body report={report} choice={choice} now={now} />}</div>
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
          <Button onClick={confirm} disabled={apply.isPending || stale || unread}>
            {apply.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Apply for everyone
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
