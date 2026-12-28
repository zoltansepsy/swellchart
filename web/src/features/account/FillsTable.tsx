import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import type { Connection, Fill } from '@/lib/account'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { ageText, amountText, FILL_KIND, priceText, sizeText } from './format'
import { unreachable, useFills, useOlderFills } from './queries'
import { isOld } from './freshness'

const small = 'block text-xs text-muted-foreground'

function Row({
  fill: f,
  instruments,
  now,
}: {
  fill: Fill
  instruments: readonly Instrument[] | undefined
  now: number
}) {
  return (
    <TableRow className="align-top">
      <TableCell>
        <time dateTime={f.ts}>{formatClock(f.ts, new Date(now))}</time>
        {f.kind !== 'trade' && <span className={small}>{FILL_KIND[f.kind]}</span>}
      </TableCell>
      <TableCell>
        {f.symbol}
        <span className={small}>{f.side === 'buy' ? 'Buy' : 'Sell'}</span>
        {f.trade_plan_id !== null ? (
          <Link to={`/plans?plan=${f.trade_plan_id}`} className={`${small} underline`}>
            Plan #{f.trade_plan_id}
          </Link>
        ) : (
          f.no_plan && <span className={small}>No plan</span>
        )}
      </TableCell>
      <TableCell className="text-right">
        <span className="price">{priceText(f.price, f.instrument, instruments)}</span>
        <span className={small}>{sizeText(f.qty, f.symbol)}</span>
      </TableCell>
      <TableCell className="text-right">
        <span className="price">
          {f.fee < 0 ? `+${amountText(-f.fee, f.fee_coin)} rebate` : amountText(f.fee, f.fee_coin)}
        </span>
        <span className={small}>{f.maker ? 'Maker' : 'Taker'}</span>
      </TableCell>
    </TableRow>
  )
}

export function FillsSection({
  connection,
  instruments,
  now,
}: {
  connection: Connection
  instruments: readonly Instrument[] | undefined
  now: number
}) {
  const query = useFills()
  const older = useOlderFills()
  const lost = unreachable(query)
  // The older of the server's last full read and of when this list was fetched.
  const readAt = Math.min(Date.parse(connection.last_sync_at!), query.dataUpdatedAt)
  const none =
    isOld(connection, now) || lost
      ? `No fills when last read, ${ageText(new Date(readAt).toISOString(), now)}.`
      : 'No fills yet.'
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-medium">Recent fills</h2>
      <p className="text-xs text-muted-foreground">
        A fill is a trade your account made: an order can take several.
      </p>
      <QueryStates
        query={query}
        label="your fills"
        skeleton={<ListSkeleton rows={3} label="your fills" />}
        isEmpty={(data) => data.executions.length === 0}
        empty={<p className="text-sm text-muted-foreground">{none}</p>}
      >
        {({ executions, next }) => (
          <>
            {lost && (
              <p className="text-sm text-warning">
                These fills could not be refreshed. Newer ones may be missing.
              </p>
            )}
            <div className="rounded-lg border bg-card">
              {/* Cells wrap, so the four columns fit a phone. */}
              <Table className="[&_td]:px-1.5 [&_td]:whitespace-normal [&_th]:px-1.5">
                <TableHeader>
                  <TableRow>
                    <TableHead>When</TableHead>
                    <TableHead>Market</TableHead>
                    <TableHead className="text-right">Price</TableHead>
                    <TableHead className="text-right">Fee</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {executions.map((f) => (
                    <Row key={f.exec_id} fill={f} instruments={instruments} now={now} />
                  ))}
                </TableBody>
              </Table>
            </div>
            {older.isError && (
              <p role="alert" className="text-sm text-destructive">
                Could not load older fills.
              </p>
            )}
            {next !== null && (
              <Button
                type="button"
                variant="outline"
                className="h-10 self-start md:h-8"
                disabled={older.isPending}
                onClick={() => older.mutate(next)}
              >
                {older.isPending ? 'Loading…' : 'Show older fills'}
              </Button>
            )}
          </>
        )}
      </QueryStates>
    </section>
  )
}
