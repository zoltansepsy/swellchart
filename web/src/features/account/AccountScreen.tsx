import { TriangleAlert, Wallet } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useMe } from '@/features/auth/me'
import { useInstruments } from '@/features/instruments/instruments'
import { useNow } from '@/hooks/useNow'
import type { Account, Connection, MarginMode } from '@/lib/account'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'
import { EquitySection } from './EquitySection'
import { FillsSection } from './FillsTable'
import { ageText, dateTimeText } from './format'
import { PositionCard } from './PositionCard'
import { unreachable, useAccount, usePositions } from './queries'
import { isOld } from './freshness'
import { shownStatus } from './statusText'
import { StatusNote } from './StatusNote'

const MARGIN_WARNING: Record<Exclude<MarginMode, 'isolated'>, string> = {
  cross:
    'Your account uses cross margin. Plans assume isolated margin. In cross margin a losing position can use your whole balance, and liquidation prices are only estimates.',
  portfolio:
    'Your account uses portfolio margin. Plans assume isolated margin. In portfolio margin a losing position can use your whole balance, and Bybit gives no liquidation price.',
}

function NotConnected({ account, isAdmin }: { account: Account; isAdmin: boolean }) {
  if (account.available && account.worker_ips.length > 0) {
    return (
      <EmptyState
        icon={Wallet}
        title="No Bybit account connected"
        action={
          <Button asChild className="h-10 md:h-8">
            <Link to="/settings/bybit">Connect in Settings</Link>
          </Button>
        }
      >
        Connect a read-only key to see your equity, positions and fills here. Swellchart cannot
        trade with it.
      </EmptyState>
    )
  }
  return (
    <EmptyState
      icon={Wallet}
      title="Not set up yet"
      action={
        isAdmin ? (
          <Button asChild variant="outline" className="h-10 md:h-8">
            <Link to="/settings/bybit">See what is missing</Link>
          </Button>
        ) : undefined
      }
    >
      An admin has to finish the Bybit connection on the server first.
    </EmptyState>
  )
}

function Positions({ connection: c, now }: { connection: Connection; now: number }) {
  const query = usePositions()
  const instruments = useInstruments().data
  const old = isOld(c, now) || unreachable(query)
  // The older of the server's last full read and of when this list was fetched.
  const readAt = Math.min(Date.parse(c.last_sync_at!), query.dataUpdatedAt)
  const none = old
    ? `No open positions when last read, ${ageText(new Date(readAt).toISOString(), now)}.`
    : 'No open positions.'
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-medium">Open positions</h2>
      <QueryStates
        query={query}
        label="your positions"
        skeleton={<ListSkeleton rows={2} label="your positions" />}
        isEmpty={(data) => data.positions.length === 0}
        empty={<p className="text-sm text-muted-foreground">{none}</p>}
      >
        {(data) => (
          <ul className="flex flex-col gap-3">
            {data.positions.map((p) => (
              <li key={`${p.symbol}:${p.position_idx}`}>
                <PositionCard
                  position={p}
                  marginMode={c.margin_mode}
                  instruments={instruments}
                  now={now}
                  stale={old}
                />
              </li>
            ))}
          </ul>
        )}
      </QueryStates>
    </section>
  )
}

const reconnect = (
  <Button asChild className="mt-1 h-10 self-start md:h-8">
    <Link to="/settings/bybit">Connect a new key</Link>
  </Button>
)

function State({
  connection: c,
  now,
  isAdmin,
  lost,
}: {
  connection: Connection
  now: number
  isAdmin: boolean
  /** The server has stopped answering. */
  lost: boolean
}) {
  const status = shownStatus(c.status)
  const synced = c.last_sync_at
  const old = isOld(c, now)
  if (synced !== null && status === 'ok' && !old && !lost) {
    return (
      <p className="text-sm text-muted-foreground">
        Last full sync{' '}
        <time dateTime={synced} title={dateTimeText(synced)}>
          {ageText(synced, now)}
        </time>
      </p>
    )
  }
  return (
    <StatusNote connection={c} now={now} isAdmin={isAdmin} unreachable={lost}>
      {synced === null && status !== 'stopped' && (
        <p>Your equity, positions and fills appear here after the first full sync.</p>
      )}
      {synced !== null && status === 'checking' && (
        <p>Until the new key is checked, you see the figures read with the old one.</p>
      )}
      {synced !== null && status !== 'checking' && status !== 'ok' && (
        <p>
          These are the last figures Swellchart read, from {formatClock(synced, new Date(now))}.
          They may have changed.
        </p>
      )}
      {synced !== null && status === 'ok' && old && !lost && (
        <p>Your account was last fully read {ageText(synced, now)}.</p>
      )}
      {status === 'stopped' && reconnect}
    </StatusNote>
  )
}

function Connected({
  connection: c,
  figures,
  now,
  isAdmin,
  lost,
}: {
  connection: Connection
  figures: Account['figures']
  now: number
  isAdmin: boolean
  lost: boolean
}) {
  const instruments = useInstruments().data
  const synced = c.last_sync_at !== null
  return (
    <div className="flex flex-col gap-4">
      <State connection={c} now={now} isAdmin={isAdmin} lost={lost} />
      {c.margin_mode !== null && c.margin_mode !== 'isolated' && (
        <div className="flex gap-2 rounded-lg border border-warning/60 bg-warning/10 p-3 text-sm">
          <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
          <p>{MARGIN_WARNING[c.margin_mode]}</p>
        </div>
      )}
      {(synced || c.equity !== null || c.fees !== null) && (
        <EquitySection connection={c} figures={figures} now={now} />
      )}
      {/* Before the first full sync an empty list would say there are no positions. */}
      {synced && (
        <>
          <Positions connection={c} now={now} />
          <FillsSection connection={c} instruments={instruments} now={now} />
        </>
      )}
    </div>
  )
}

/** The member's own Bybit account, read only: equity, positions, fee rates and fills. */
export function AccountScreen() {
  const me = useMe()
  const query = useAccount()
  const now = useNow(30_000)
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const isAdmin = me.data?.role === 'admin'
  return (
    <div className="h-full overflow-y-auto">
      <div className={cn('mx-auto flex max-w-3xl flex-col gap-4 p-4', inspectorOpen && 'xl:pr-84')}>
        <header className="flex flex-wrap items-baseline justify-between gap-2">
          <h1 className="text-xl font-semibold">Bybit account</h1>
          <Link to="/settings/bybit" className="text-sm underline underline-offset-3">
            Connection settings
          </Link>
        </header>
        <QueryStates
          query={query}
          label="your Bybit account"
          skeleton={<ListSkeleton rows={3} label="your Bybit account" />}
        >
          {(account) =>
            account.connection ? (
              <Connected
                connection={account.connection}
                figures={account.figures}
                now={now}
                isAdmin={isAdmin}
                lost={unreachable(query)}
              />
            ) : (
              <NotConnected account={account} isAdmin={isAdmin} />
            )
          }
        </QueryStates>
      </div>
    </div>
  )
}
