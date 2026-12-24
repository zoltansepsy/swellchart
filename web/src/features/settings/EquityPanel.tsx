import { TriangleAlert } from 'lucide-react'
import { useId, type ReactNode } from 'react'
import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { Age } from '@/features/account/Age'
import { useAccount } from '@/features/account/queries'
import { readLongAgo } from '@/features/account/freshness'
import { ageText } from '@/features/account/text'
import { useServerNow } from '@/features/account/useServerNow'
import { formatUsd } from '@/features/plans/format'

const percent = (fraction: number) => `${Number((fraction * 100).toFixed(2))}%`

function Source({ name, used, children }: { name: string; used: boolean; children: ReactNode }) {
  return (
    <li className="flex flex-col gap-0.5 py-2">
      <p className="flex items-center gap-2 text-sm font-medium">
        {name}
        {used && <span className="rounded-md border px-1.5 text-xs">In use</span>}
      </p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-sm text-muted-foreground">
        {children}
      </div>
    </li>
  )
}

/** Both equity figures and which one sizes new plans. One is never used in place of the other. */
export function EquityPanel({ riskPerTrade }: { riskPerTrade: number }) {
  const id = useId()
  const account = useAccount()
  const at = useServerNow()

  if (account.isPending) return <Skeleton className="h-60 w-full" aria-hidden />
  if (!account.data) {
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <p>Your Bybit equity could not be loaded.</p>
        <Button type="button" size="sm" variant="outline" onClick={() => void account.refetch()}>
          Try again
        </Button>
      </div>
    )
  }
  const { figures: f, connection } = account.data
  if (!f) return null

  const risks = (equity: number) => (
    <span>
      One plan risks <span className="price">{formatUsd(equity * riskPerTrade)}</span> at{' '}
      {percent(riskPerTrade)}
    </span>
  )
  const read = f.bybit_equity_read_at
  const old = f.bybit_equity_old || (read !== null && readLongAgo(read, at))
  return (
    <section aria-labelledby={id} className="flex flex-col gap-2 rounded-lg border bg-card p-4">
      <h3 id={id} className="text-sm font-medium">
        Equity for new plans
      </h3>
      {f.equity_source === 'bybit' && f.equity_message && (
        <div className="flex gap-2 rounded-lg border border-warning/60 bg-warning/10 p-3 text-sm">
          <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
          <p>{f.equity_message}</p>
        </div>
      )}
      <ul className="divide-y border-y">
        <Source name="My own figure" used={f.equity_source === 'manual'}>
          {f.manual_equity_usd === null ? (
            <span>Not set</span>
          ) : (
            <>
              <span className="price text-foreground">{formatUsd(f.manual_equity_usd)}</span>
              {risks(f.manual_equity_usd)}
            </>
          )}
        </Source>
        <Source name="Bybit account" used={f.equity_source === 'bybit'}>
          {!connection ? (
            <span>
              Not connected. With this source, no plans are made until you connect an account.{' '}
              <Link to="/settings/bybit" className="underline underline-offset-3">
                Bybit connection
              </Link>
            </span>
          ) : f.bybit_equity_usd === null || read === null ? (
            <span>Not read yet. With this source, no plans are made until it is.</span>
          ) : (
            <>
              <span className="price text-foreground">{formatUsd(f.bybit_equity_usd)}</span>
              <Age iso={read} now={at} stale={old} />
              {f.bybit_equity_usd <= 0 ? (
                <span>Plans cannot be sized on this.</span>
              ) : (
                <>
                  {risks(f.bybit_equity_usd)}
                  {old && f.equity_source === 'bybit' && (
                    <span>New plans still use this figure and say how old it is.</span>
                  )}
                </>
              )}
            </>
          )}
        </Source>
      </ul>
      <div className="flex flex-col gap-0.5 text-xs text-muted-foreground">
        {connection?.last_sync_at && <p>Last full sync {ageText(connection.last_sync_at, at)}.</p>}
        <p>
          The Bybit figure is your whole unified trading account in USD. It can include holdings you
          do not trade with.
        </p>
        <p>
          A change applies to new plans. Plans already made and backtests already queued keep their
          size.
        </p>
      </div>
    </section>
  )
}
