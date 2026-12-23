import type { UseQueryResult } from '@tanstack/react-query'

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
import type { Fill } from '@/lib/account'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { amountText, FILL_KIND, priceText, sizeText } from './format'
import { useFills } from './queries'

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
  instruments,
  now,
}: {
  instruments: readonly Instrument[] | undefined
  now: number
}) {
  const query = useFills()
  const fills = query.data?.pages.flatMap((page) => page.executions)
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-sm font-medium">Recent fills</h2>
      <QueryStates
        // A failed older page must not replace the fills that are shown.
        query={{
          data: fills,
          error: query.error,
          isPending: query.isPending,
          isError: fills === undefined && query.isError,
          isFetching: query.isFetching,
          refetch: query.refetch as unknown as UseQueryResult<Fill[]>['refetch'],
        }}
        label="your fills"
        skeleton={<ListSkeleton rows={3} label="your fills" />}
        empty={<p className="text-sm text-muted-foreground">No fills yet.</p>}
      >
        {(shown) => (
          <>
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
                  {shown.map((f) => (
                    <Row key={f.exec_id} fill={f} instruments={instruments} now={now} />
                  ))}
                </TableBody>
              </Table>
            </div>
            {query.isFetchNextPageError && (
              <p role="alert" className="text-sm text-destructive">
                Could not load older fills.
              </p>
            )}
            {query.hasNextPage && (
              <Button
                type="button"
                variant="outline"
                className="h-10 self-start md:h-8"
                disabled={query.isFetchingNextPage}
                onClick={() => void query.fetchNextPage()}
              >
                {query.isFetchingNextPage ? 'Loading…' : 'Show older fills'}
              </Button>
            )}
          </>
        )}
      </QueryStates>
    </section>
  )
}
