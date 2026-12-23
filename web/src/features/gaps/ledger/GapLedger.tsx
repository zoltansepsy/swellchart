import { useQueryClient } from '@tanstack/react-query'
import { Layers } from 'lucide-react'
import { useMemo, useState } from 'react'

import { useLayout } from '@/app/layout'
import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton, TableSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { delayText, useInstruments } from '@/features/instruments/instruments'
import { selectGap, useGapList } from '@/features/gaps/api'
import { marketLabel } from '@/features/gaps/format'
import { GapCards } from '@/features/gaps/ledger/GapCards'
import { GapTable } from '@/features/gaps/ledger/GapTable'
import { LedgerFilters as LedgerFiltersBar } from '@/features/gaps/ledger/LedgerFilters'
import {
  DEFAULT_LEDGER,
  isDefaultLedger,
  ledgerQuery,
  sortGaps,
  type LedgerFilters,
} from '@/features/gaps/ledger/model'
import { useLedger } from '@/features/gaps/ledger/store'
import { useGapMarkets, useShowMinorGaps } from '@/features/gaps/settings'
import { formatClock } from '@/lib/format'
import type { Gap, GapPage } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const NUMBER = new Intl.NumberFormat('en-US')

/**
 * When the distances' prices are from. A market with late data is named with its own price time,
 * as the request's time would not say it.
 */
function distancesFrom(page: GapPage, instruments: Instrument[]): string {
  const late = page.prices.flatMap((p) => {
    const market = instruments.find((i) => i.key === p.instrument)
    const delay = market && delayText(market)
    return delay
      ? [
          `${marketLabel(p.instrument, instruments).symbol}: ${formatClock(p.price_at)}, ` +
            `as its data arrives ${delay} late.`,
        ]
      : []
  })
  const from = "Distances from each market's last 1m close"
  return late.length === 0
    ? `${from} at ${formatClock(page.as_of)}.`
    : [`${from}.`, ...late].join(' ')
}

/** Filters, the query and its four states, then the table (or cards on a phone) and a footer. */
export function GapLedger({ variant }: { variant: 'screen' | 'drawer' }) {
  const client = useQueryClient()
  const filters = useLedger()
  const { sort, reset, setFilters } = filters
  const showMinor = useShowMinorGaps()
  const markets = useGapMarkets()
  const instrumentList = useInstruments().data
  const instruments = useMemo(() => instrumentList ?? [], [instrumentList])
  const { mode } = useLayout()
  const phone = mode === 'phone'
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const selection = useUi((s) => s.selection)
  const selectedId = selection?.kind === 'gap' ? selection.id : null
  // The drawer is always the CME ledger, with its own market, status and minor filters (not kept,
  // never written to the screen's): a market of the screen's FVG view would list nothing there.
  const [local, setLocal] = useState<Pick<LedgerFilters, 'market' | 'status' | 'minor'>>({
    market: DEFAULT_LEDGER.market,
    status: DEFAULT_LEDGER.status,
    minor: DEFAULT_LEDGER.minor,
  })
  const drawer = variant === 'drawer'
  const kind = drawer ? 'cme' : filters.kind
  // A stored market that is not one of this kind's markets falls back to all.
  const known = kind === 'cme' ? markets.cme : markets.fvg
  const base = drawer ? { ...DEFAULT_LEDGER, ...local } : filters
  const effective: LedgerFilters = {
    ...base,
    kind,
    market: base.market === 'all' || known.includes(base.market) ? base.market : 'all',
  }
  const onChange = drawer
    ? (patch: Partial<LedgerFilters>) => setLocal((l) => ({ ...l, ...patch }))
    : setFilters
  const resetFilters = drawer
    ? () =>
        setLocal({
          market: DEFAULT_LEDGER.market,
          status: DEFAULT_LEDGER.status,
          minor: DEFAULT_LEDGER.minor,
        })
    : reset
  const query = useGapList(ledgerQuery(effective, showMinor), { refetchInterval: 60_000 })
  const nameFor = useMemo(
    () => (key: string) => marketLabel(key, instruments).symbol,
    [instruments],
  )
  const sorted = useMemo(
    () => (query.data ? sortGaps(query.data.gaps, sort, nameFor) : []),
    [query.data, sort, nameFor],
  )
  const onSelect = (gap: Gap) => selectGap(client, gap)
  const onSort = useLedger((s) => s.setSort)

  const defaults = isDefaultLedger(effective)
  const empty = (
    <EmptyState
      compact
      icon={Layers}
      title={defaults ? 'No gaps yet' : 'No gaps match these filters'}
      action={
        defaults ? undefined : (
          <Button variant="outline" onClick={resetFilters}>
            Reset filters
          </Button>
        )
      }
    >
      {defaults ? 'Gaps appear here once CME data is in and the fill tracker has run.' : undefined}
    </EmptyState>
  )

  return (
    <div
      className={cn(
        'flex min-h-0 flex-col gap-3',
        variant === 'screen' && 'p-4',
        variant === 'drawer' && 'p-2',
        variant === 'screen' && inspectorOpen && 'xl:pr-84',
      )}
    >
      <LedgerFiltersBar
        variant={variant}
        filters={effective}
        sort={sort}
        phone={phone}
        markets={markets}
        instruments={instruments}
        showMinorSetting={showMinor}
        onChange={onChange}
      />
      <QueryStates<GapPage>
        query={query}
        label="gap ledger"
        compact
        isEmpty={(page) => page.gaps.length === 0}
        empty={empty}
        skeleton={
          phone ? (
            <ListSkeleton label="gap ledger" />
          ) : (
            <TableSkeleton label="gap ledger" columns={8} />
          )
        }
      >
        {(page) => (
          <div className="flex flex-col gap-2">
            {phone ? (
              <GapCards
                gaps={sorted}
                selectedId={selectedId}
                onSelect={onSelect}
                instruments={instruments}
              />
            ) : (
              <GapTable
                gaps={sorted}
                kind={effective.kind}
                density={variant === 'drawer' ? 'compact' : 'comfortable'}
                sort={sort}
                onSort={onSort}
                selectedId={selectedId}
                onSelect={onSelect}
                instruments={instruments}
                caption={`${effective.kind === 'cme' ? 'CME gaps' : 'Fair value gaps'}, ${NUMBER.format(sorted.length)} shown`}
              />
            )}
            <p className="px-1 text-xs text-muted-foreground">
              {NUMBER.format(page.gaps.length)} gaps
              {page.has_more &&
                ` (newest ${NUMBER.format(page.gaps.length)} of ${NUMBER.format(page.total)}: narrow the filters to see older ones)`}
              . {distancesFrom(page, instruments)} Spot ≈ uses the current basis, so it is
              approximate.
            </p>
          </div>
        )}
      </QueryStates>
    </div>
  )
}
