import { Loader2 } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'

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
import { useStartBacktest, type StartOutcome } from '@/features/backtests/api'
import { toBody, type StartValues } from '@/features/backtests/startForm'
import { candleList } from '@/features/backtests/words'
import { formatUsd } from '@/features/plans/format'
import { cpuHoursText, durationText, rangeText } from '@/lib/backtests'

export interface StartSummary {
  values: StartValues
  /** What the run would cover, [start, end). */
  start: string
  end: string
  seconds: number
  cpuSeconds: number
  /** The same run without 15m; null when 15m is not in it, or nothing else would be. */
  secondsWithout15m: number | null
}

export function StartDialog({
  summary,
  open,
  onOpenChange,
}: {
  summary: StartSummary | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const start = useStartBacktest()
  const navigate = useNavigate()
  const [failure, setFailure] = useState<Exclude<StartOutcome, { kind: 'started' }> | null>(null)
  // Two clicks in one tick both see the button enabled.
  const sent = useRef(false)

  const change = (next: boolean) => {
    if (!next) {
      if (start.isPending) return
      setFailure(null)
      sent.current = false
    }
    onOpenChange(next)
  }
  const confirm = () => {
    if (sent.current || !summary) return
    sent.current = true
    setFailure(null)
    start.mutate(toBody(summary.values), {
      onSuccess: (outcome) => {
        if (outcome.kind === 'started') {
          void navigate(`/backtests/${outcome.id}`)
          return
        }
        setFailure(outcome)
        sent.current = false
      },
      onError: () => {
        sent.current = false
      },
    })
  }

  return (
    <AlertDialog open={open} onOpenChange={change}>
      <AlertDialogContent className="max-h-[85dvh] overflow-y-auto data-[size=default]:sm:max-w-md">
        <AlertDialogHeader>
          <AlertDialogTitle>Start this backtest?</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="flex flex-col gap-2">
              {summary && (
                <>
                  <p>
                    {rangeText(summary.start, summary.end)} on candles of{' '}
                    {candleList(summary.values.timeframes)}, sized for an equity of{' '}
                    {formatUsd(Number(summary.values.equity))} with your current risk settings.
                  </p>
                  <p>
                    It takes about {durationText(summary.seconds)} once it starts and uses about{' '}
                    {cpuHoursText(summary.cpuSeconds)} of paid server time.
                  </p>
                  {summary.secondsWithout15m !== null && (
                    <p>
                      Without 15m candles it would take about{' '}
                      {durationText(summary.secondsWithout15m)} instead of{' '}
                      {durationText(summary.seconds)}.
                    </p>
                  )}
                  <p>
                    You can leave the page, and cancel it at any time. A cancelled run leaves no
                    report.
                  </p>
                </>
              )}
            </div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        {failure && (
          <p role="alert" className="text-sm text-destructive">
            {failure.kind === 'active' && (
              <>
                You already have a backtest queued or running.{' '}
                {failure.id !== null && (
                  <Link to={`/backtests/${failure.id}`} className="underline underline-offset-3">
                    Open #{failure.id}
                  </Link>
                )}
              </>
            )}
            {failure.kind === 'unknown' &&
              'The API did not answer, so it is not known whether the backtest was queued. Look at the list before starting again.'}
            {failure.kind === 'refused' && failure.message}
          </p>
        )}
        <AlertDialogFooter>
          <AlertDialogCancel disabled={start.isPending}>Cancel</AlertDialogCancel>
          <Button onClick={confirm} disabled={start.isPending || !summary}>
            {start.isPending && <Loader2 className="animate-spin" aria-hidden />}
            Start backtest
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
