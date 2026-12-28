import { FlaskConical, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { Hint } from '@/components/Hint'
import { QueryStates } from '@/components/QueryStates'
import { CardSkeleton, ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useAccount } from '@/features/account/queries'
import { ageText } from '@/features/account/text'
import { useServerNow } from '@/features/account/useServerNow'
import { useMe } from '@/features/auth/me'
import { useBacktests, useCalibration } from '@/features/backtests/api'
import { RunList } from '@/features/backtests/RunList'
import { StartPanel } from '@/features/backtests/StartPanel'
import { Notice } from '@/features/settings/Notice'
import { combineQueries, useAnalysisSettings, useUserSettings } from '@/features/settings/queries'
import { isActive, type BacktestSummary } from '@/lib/backtests'
import type { Timeframe } from '@/lib/contract'

/** The admins' way to the Calibration screen, with what is in force. */
function CalibrationLink() {
  const { data } = useCalibration()
  const state =
    data && (data.current ? (data.current.valid ? 'in force' : 'no longer valid') : 'none yet')
  return (
    <Link
      to="/backtests/calibration"
      className="rounded-sm text-sm underline underline-offset-3 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      Calibration
      {state && <span className="ml-1 text-xs text-muted-foreground">({state})</span>}
    </Link>
  )
}

function Form(props: {
  params: URLSearchParams
  isAdmin: boolean
  asked: boolean
  dialogOpen: boolean
  onDialogOpenChange: (open: boolean) => void
  onClose?: () => void
}) {
  const query = combineQueries(useAnalysisSettings(), useUserSettings())
  const account = useAccount()
  const at = useServerNow()
  const userSettings = query.data?.[1]
  // Right after the source is switched, the held account answer can still be of the other one.
  const behind =
    userSettings?.risk.equity_source === 'bybit' && account.data?.figures?.equity_source !== 'bybit'
  // Asked for once more, then the form opens without a figure: it must not wait for ever.
  const waiting =
    behind && !account.isFetchedAfterMount && !account.isError && account.fetchStatus !== 'paused'
  const { refetch, isFetching } = account
  useEffect(() => {
    if (waiting && !isFetching) void refetch()
  }, [waiting, isFetching, refetch])
  // A form on screen stays: a connection that returns must not take away what was typed in it.
  const [shown, setShown] = useState(false)
  if (!shown && query.data && !waiting) setShown(true)
  const skeleton = <CardSkeleton label="start form" />
  return (
    <QueryStates query={query} label="start form" skeleton={skeleton} compact>
      {([analysis, user]) => {
        const bybit = user.risk.equity_source === 'bybit'
        // The form reads its start values once, so it waits for the account's figure.
        if (waiting && !shown) return skeleton
        const answer = account.data?.figures
        // Only an answer that says its equity is Bybit's may be labelled so.
        const figures = answer?.equity_source === 'bybit' ? answer : undefined
        // The own figure never stands in for the account's.
        const equity = bybit ? (figures?.equity_usd ?? null) : user.risk.account_equity_usd
        const read = bybit ? (figures?.bybit_equity_read_at ?? null) : null
        return (
          <StartPanel
            key={props.params.toString()}
            {...props}
            analysed={analysis.data.timeframes as Timeframe[]}
            backfillStart={analysis.data.backfill_start}
            equity={equity === null ? null : Math.round(equity * 100) / 100}
            equityHint={
              equity !== null && read !== null
                ? `From your Bybit account, read ${ageText(read, at)}.`
                : undefined
            }
          />
        )
      }}
    </QueryStates>
  )
}

function ActiveNotice({ run }: { run: BacktestSummary }) {
  return (
    <Notice>
      One backtest at a time:{' '}
      <Link to={`/backtests/${run.id}`} className="underline underline-offset-3">
        #{run.id} is {run.status}
      </Link>
      .
    </Notice>
  )
}

/** The member's own backtests and the form that starts one (spec: Walk-forward replay). */
export function BacktestsScreen() {
  const query = useBacktests()
  const [params, setParams] = useSearchParams()
  const isAdmin = useMe().data?.role === 'admin'
  // Kept open while a start is being answered, though the list may already show the new run.
  const [dialogOpen, setDialogOpen] = useState(false)
  const asked = params.get('new') === '1'
  const runs = query.data
  const active = runs?.find((r) => isActive(r.status))
  const empty = runs?.length === 0
  const formOpen = runs !== undefined && (empty || asked) && (!active || dialogOpen)
  const newButton = useRef<HTMLButtonElement>(null)
  // Closing the form gives the focus back to the button that opens it.
  const refocus = useRef(false)
  useEffect(() => {
    if (formOpen || !refocus.current) return
    refocus.current = false
    newButton.current?.focus()
  }, [formOpen])

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 p-4">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="flex items-center gap-2 text-xl font-semibold">
            Backtests
            <Hint term="backtest" bare />
          </h1>
          <p className="text-sm text-muted-foreground">
            Replays past prices with the same rules as the app uses today and shows what each plan
            would have done, after fees, slippage and funding. Past results do not say what comes
            next. Analysis, not advice.
          </p>
        </div>
        <div className="flex items-center gap-3">
          {isAdmin && <CalibrationLink />}
          {!formOpen && (
            <Button
              ref={newButton}
              variant="outline"
              disabled={!!active || runs === undefined}
              onClick={() => setParams({ new: '1' })}
            >
              <Plus aria-hidden />
              New backtest
            </Button>
          )}
        </div>
      </header>
      {active && !dialogOpen && <ActiveNotice run={active} />}
      {empty && (
        <EmptyState compact icon={FlaskConical} title="Nothing tested yet">
          Replay past years to see what the plans would have done. It runs in the background and
          takes hours: choose the years below, then press “Review and start”.
        </EmptyState>
      )}
      {formOpen && (
        <Form
          params={params}
          isAdmin={isAdmin}
          asked={asked}
          dialogOpen={dialogOpen}
          onDialogOpenChange={setDialogOpen}
          onClose={
            empty
              ? undefined
              : () => {
                  refocus.current = true
                  setParams({})
                }
          }
        />
      )}
      <QueryStates query={query} label="backtests" skeleton={<ListSkeleton label="backtests" />}>
        {(list) => (list.length ? <RunList runs={list} /> : null)}
      </QueryStates>
    </div>
  )
}
