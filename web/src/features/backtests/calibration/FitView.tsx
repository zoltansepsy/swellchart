import { ArrowLeft, SearchX, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { CardSkeleton } from '@/components/Skeletons'
import { useBacktest, useCalibration, useFit } from '@/features/backtests/api'
import { ApplyButton } from '@/features/backtests/calibration/ApplyButton'
import { ApplyDialog, type ApplyChoice } from '@/features/backtests/calibration/ApplyDialog'
import { CurveSetCard } from '@/features/backtests/calibration/CurveSetCard'
import { FIT_STATUS, manyUndecided } from '@/features/backtests/calibration/texts'
import { TuningCard } from '@/features/backtests/calibration/TuningCard'
import { candleName } from '@/features/backtests/words'
import { countText, type Backtest } from '@/lib/backtests'
import type { FitDetail, FitReport } from '@/lib/calibration'
import type { Timeframe } from '@/lib/contract'

const link =
  'rounded-sm underline underline-offset-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50'

function shownCounts(run: Backtest | undefined): Partial<Record<Timeframe, number>> {
  const groups = run?.report?.scenarios.by_timeframe ?? {}
  return Object.fromEntries(Object.entries(groups).map(([tf, s]) => [tf, s.scenarios]))
}

/** Counts price had not decided are in no sample: where that is many, it is said first. */
function Undecided({ report }: { report: FitReport }) {
  // The run gives the number of counts each timeframe showed; without it the bare number decides.
  const { query } = useBacktest(report.fitted_on.run_id)
  const found = manyUndecided(report.excluded, shownCounts(query.data))
  if (!found.length) return null
  return (
    <div className="flex gap-2 rounded-lg border bg-card p-3 text-sm">
      <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <ul className="flex flex-col gap-1">
        {found.map(({ timeframe, n, of }) => (
          <li key={timeframe}>
            On {candleName(timeframe)} candles, price had not decided {countText(n, 'count')}
            {of ? ` of ${of.toLocaleString('en-US')} (${Math.round((n / of) * 100)}%)` : ''} when
            the run ended. They are in no sample, so its figures say nothing about them.
          </li>
        ))}
      </ul>
    </div>
  )
}

function Report({ fit, report }: { fit: FitDetail; report: FitReport }) {
  const calibration = useCalibration()
  const [choice, setChoice] = useState<ApplyChoice | null>(null)
  const open = (weights: boolean) => {
    if (calibration.data) setChoice({ weights, seen: calibration.data, openedAt: Date.now() })
  }
  const loading = !calibration.data
  return (
    <>
      {report.earlier_fits > 0 && (
        <p className="text-sm text-muted-foreground">
          {countText(report.earlier_fits, 'earlier fit')} already looked at the test years. The more
          often they are used to choose, the less they prove.
        </p>
      )}
      <Undecided report={report} />
      {report.decided_after_left > 0 && (
        <p className="text-sm text-muted-foreground">
          Price decided {countText(report.decided_after_left, 'count')} only after it had left the
          list of current counts.
        </p>
      )}
      <CurveSetCard title="Curves as replayed" set={report.replayed} excluded={report.excluded}>
        <p className="text-xs text-muted-foreground">
          A plan with a reward to risk below {report.fitted_on.min_reward_to_risk} gets no figure.
        </p>
        <ApplyButton
          label="Apply these curves…"
          blocked={fit.blocked.curves}
          loading={loading}
          onClick={() => open(false)}
        />
      </CurveSetCard>
      {report.tuning && <TuningCard tuning={report.tuning} />}
      {report.rescored && (
        <CurveSetCard
          title="Curves with the tuned weights"
          set={report.rescored}
          excluded={report.excluded}
          rescored
        >
          <ApplyButton
            label="Apply these curves and the tuned weights…"
            blocked={fit.blocked.weights}
            loading={loading}
            onClick={() => open(true)}
          />
        </CurveSetCard>
      )}
      {report.notes.length > 0 && (
        <ul className="list-disc pl-5 text-xs text-muted-foreground">
          {report.notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
      <ApplyDialog fitId={fit.id} report={report} choice={choice} onClose={() => setChoice(null)} />
    </>
  )
}

export function FitView({ id }: { id: number | null }) {
  const { query, missing } = useFit(id)
  const fit = missing ? undefined : query.data
  return (
    <div className="flex flex-col gap-4">
      <Link
        to="/backtests/calibration"
        className={`${link} inline-flex items-center gap-1 self-start text-sm`}
      >
        <ArrowLeft className="size-4" aria-hidden />
        Calibration
      </Link>
      {missing ? (
        <EmptyState icon={SearchX} title="This fit was not found">
          It may belong to another admin.
        </EmptyState>
      ) : fit ? (
        <>
          <header className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h1 className="text-xl font-semibold">Fit #{fit.id}</h1>
            <span role="status" className="text-sm">
              {FIT_STATUS[fit.status]}
            </span>
            <Link to={`/backtests/${fit.backtest_id}`} className={`${link} text-sm`}>
              Backtest #{fit.backtest_id}
            </Link>
          </header>
          {(fit.status === 'queued' || fit.status === 'running') && (
            <p className="text-sm text-muted-foreground">
              {fit.detail ?? 'A fit takes minutes. It changes nothing by itself.'}
            </p>
          )}
          {fit.status === 'failed' && (
            <div className="rounded-lg border bg-card p-3 text-sm">
              <p className="font-medium">The fit failed</p>
              {fit.error && <p className="break-words">{fit.error}</p>}
            </div>
          )}
          {fit.report && <Report fit={fit} report={fit.report} />}
        </>
      ) : query.isError ? (
        <ErrorState
          error={query.error}
          retrying={query.isFetching}
          onRetry={() => void query.refetch()}
        />
      ) : (
        <CardSkeleton label="fit" />
      )}
    </div>
  )
}
