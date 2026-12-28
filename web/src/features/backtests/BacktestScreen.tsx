import { ArrowLeft, SearchX } from 'lucide-react'
import { lazy, Suspense } from 'react'
import { Link, useParams } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Hint } from '@/components/Hint'
import { CardSkeleton } from '@/components/Skeletons'
import { stampText } from '@/features/account/text'
import { useBacktest } from '@/features/backtests/api'
import { RunEnded } from '@/features/backtests/RunEnded'
import { RunProgress } from '@/features/backtests/RunProgress'
import { RunStatusBadge } from '@/features/backtests/RunStatusBadge'
import { STATUS_WORDS } from '@/features/backtests/startForm'
import { candleList } from '@/features/backtests/words'
import { formatUsd } from '@/features/plans/format'
import { marketText, rangeText, type Backtest } from '@/lib/backtests'
import { formatClock } from '@/lib/format'

// Loaded on demand, so a progress page brings no chart code.
const Report = lazy(() =>
  import('@/features/backtests/report/Report').then((m) => ({ default: m.Report })),
)

const link =
  'rounded-sm underline underline-offset-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50'

function Back() {
  return (
    <Link to="/backtests" className={`${link} inline-flex items-center gap-1 self-start text-sm`}>
      <ArrowLeft className="size-4" aria-hidden />
      All backtests
    </Link>
  )
}

const FEE_WORDS = {
  own: 'your own rate',
  account: 'your Bybit taker rate',
  default: 'the default rate',
}

/** Which equity and fee the run was queued with; nothing for runs from before that was stored. */
function SizedWith({ run }: { run: Backtest }) {
  const source = run.equity_source
  if (!source) return null
  const from =
    source === 'bybit'
      ? `your Bybit account${run.equity_read_at ? ` as read ${stampText(run.equity_read_at)}` : ''}`
      : source === 'manual'
        ? 'your own figure'
        : 'as given at the start'
  return (
    <p className="text-xs text-muted-foreground">
      Sized on <span className="price">{formatUsd(run.equity_usd)}</span>, {from}
      {run.fee_source && `. Fees: ${FEE_WORDS[run.fee_source]}`}.
    </p>
  )
}

function Header({ run }: { run: Backtest }) {
  const trimmed = run.requested_start !== run.start || run.requested_end !== run.end
  return (
    <header className="flex flex-col gap-1">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <h1 className="text-xl font-semibold">Backtest #{run.id}</h1>
        <Hint term="backtest" bare />
        <RunStatusBadge status={run.status} />
        <span className="text-sm">{rangeText(run.start, run.end)}</span>
      </div>
      <p className="text-sm text-muted-foreground">
        {marketText(run.instrument, run.plan_instrument)}
        {run.timeframes && `. Candle lengths: ${candleList(run.timeframes)}`}.
      </p>
      {trimmed && (
        <p className="text-xs text-muted-foreground">
          Asked for {rangeText(run.requested_start, run.requested_end)}
        </p>
      )}
      <SizedWith run={run} />
      {/* Announces a change of status, never a percentage. */}
      <span role="status" className="sr-only">
        Backtest {run.id} is {STATUS_WORDS[run.status]}
      </span>
    </header>
  )
}

function Body({ run }: { run: Backtest }) {
  if (run.status === 'queued' || run.status === 'running') return <RunProgress run={run} />
  if (run.status !== 'succeeded') return <RunEnded run={run} />
  if (!run.report) {
    return <p className="text-sm text-muted-foreground">This run has no report.</p>
  }
  return (
    <Suspense fallback={<CardSkeleton label="report" />}>
      <Report run={run} report={run.report} />
    </Suspense>
  )
}

/** One backtest: its progress, how it ended, or its report. */
export function BacktestScreen() {
  const param = useParams().id ?? ''
  const id = /^\d+$/.test(param) && Number.isSafeInteger(Number(param)) ? Number(param) : null
  const { query, missing } = useBacktest(id)
  const run = missing ? undefined : query.data
  const stale = run && (query.isError || query.fetchStatus === 'paused')

  return (
    <div className="@container mx-auto flex w-full max-w-5xl flex-col gap-4 p-4">
      <Back />
      {missing ? (
        <EmptyState icon={SearchX} title="This backtest was not found">
          It may belong to another member.{' '}
          <Link to="/backtests" className={link}>
            See your backtests
          </Link>
        </EmptyState>
      ) : run ? (
        <>
          <Header run={run} />
          {stale && (
            <p className="text-sm text-warning">
              Not updated since {formatClock(new Date(query.dataUpdatedAt).toISOString())}.
            </p>
          )}
          <Body run={run} />
        </>
      ) : query.isError ? (
        <ErrorState
          error={query.error}
          retrying={query.isFetching}
          onRetry={() => void query.refetch()}
        />
      ) : (
        <CardSkeleton label="backtest" />
      )}
    </div>
  )
}
