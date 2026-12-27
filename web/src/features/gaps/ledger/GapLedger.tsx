import { useQueryClient } from '@tanstack/react-query'
import { Layers } from 'lucide-react'
import { useMemo, useState } from 'react'

import { useLayout } from '@/app/layout'
import { EmptyState } from '@/components/EmptyState'
import { Fold } from '@/components/Fold'
import { Hint } from '@/components/Hint'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton, TableSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { delayText, plainName, useInstruments } from '@/features/instruments/instruments'
import { selectGap, useGapList } from '@/features/gaps/api'
import { marketLabel } from '@/features/gaps/format'
import { label } from '@/features/help/terms'
import { GapCards } from '@/features/gaps/ledger/GapCards'
import { GapTable } from '@/features/gaps/ledger/GapTable'
import { LedgerFilters as LedgerFiltersBar } from '@/features/gaps/ledger/LedgerFilters'
import {
  DEFAULT_LEDGER,
  isDefaultLedger,
  ledgerQuery,
  sortGaps,
  type LedgerFilters,
  listFit,
  marketOptions,
} from '@/features/gaps/ledger/model'
import { useElementWidth } from '@/features/gaps/stats/useElementWidth'
import { useLedger } from '@/features/gaps/ledger/store'
import { useGapMarkets, useShowMinorGaps } from '@/features/gaps/settings'
import { formatClock } from '@/lib/format'
import type { Gap, GapPage } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const NUMBER = new Intl.NumberFormat('en-US')

const NAMES = new Intl.ListFormat('en-GB')

/**
 * What "Away from price" is measured from, and as of when: the time of each market's price, not of
 * the request. Markets with the same time and the same delay share one sentence.
 */
function distancesFrom(page: GapPage, instruments: Instrument[]): string {
  const groups = new Map<string, { names: string[]; at: string; delay: string | null }>()
  for (const p of page.prices) {
    const market = instruments.find((i) => i.key === p.instrument)
    const delay = (market && delayText(market)) || null
    const at = formatClock(p.price_at)
    const { symbol, venue } = marketLabel(p.instrument, instruments)
    const name = plainName(symbol) + (venue && venue !== 'CME' ? ` (${venue})` : '')
    const group = groups.get(`${at} ${delay}`)
    if (group) group.names.push(name)
    else groups.set(`${at} ${delay}`, { names: [name], at, delay })
  }
  const from =
    `${label('away')} is measured from the last 1-minute price of the gap's own market ` +
    '(for a CME gap the CME price)'
  const [first, ...rest] = [...groups.values()]
  if (!first) return `${from}.`
  if (rest.length === 0 && !first.delay) return `${from}, as of ${first.at}.`
  const sentences = [first, ...rest].map(({ names, at, delay }) => {
    const late = delay
      ? `, as ${names.length > 1 ? 'their' : 'its'} data arrives ${delay} late`
      : ''
    return `${NAMES.format(names)}: as of ${at}${late}.`
  })
  return [`${from}.`, ...sentences].join(' ')
}

/** What the filters are, for the closed "Filter" line: every one that is not at its default. */
function filterSummary(
  f: LedgerFilters,
  markets: { value: string; label: string }[],
  showMinor: boolean,
): string {
  const parts = [f.kind === 'cme' ? 'CME gaps' : 'Fair value gaps', f.status as string]
  if (f.market !== 'all') parts.push(markets.find((m) => m.value === f.market)?.label ?? f.market)
  if (f.kind === 'cme' && f.minor !== null && f.minor !== showMinor) {
    parts.push(f.minor ? 'minor gaps shown' : 'minor gaps hidden')
  }
  if (f.kind === 'fvg' && f.fvgTf !== 'all') parts.push(`${f.fvgTf} candles`)
  return parts.join(', ')
}

/** One line on what the list is, with the term's hint. */
function Intro({ kind }: { kind: LedgerFilters['kind'] }) {
  const cme = kind === 'cme'
  return (
    <p className="text-sm text-muted-foreground">
      {cme
        ? 'Price areas the CME skipped while it was closed.'
        : 'Price areas that a fast move left behind.'}{' '}
      <Hint term={cme ? 'cme-gap' : 'fair-value-gap'} bare />
    </p>
  )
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
  const [listRef, listWidth] = useElementWidth<HTMLDivElement>()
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
    () => (key: string) => plainName(marketLabel(key, instruments).symbol),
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

  const fit = listFit(listWidth, effective.kind)
  const filterBar = (
    <LedgerFiltersBar
      variant={variant}
      filters={effective}
      sort={sort}
      cards={phone || fit === 'cards'}
      markets={markets}
      instruments={instruments}
      showMinorSetting={showMinor}
      onChange={onChange}
    />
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
      {phone && !drawer ? (
        <Fold
          id="gap-filters"
          title="Filter"
          summary={filterSummary(effective, marketOptions(kind, markets, instruments), showMinor)}
          pro="open"
          className="border-t-0"
        >
          {filterBar}
        </Fold>
      ) : (
        filterBar
      )}
      {!drawer && <Intro kind={effective.kind} />}
      {/* Its width decides between the table and the cards. */}
      <div ref={listRef}>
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
              {/* Above the list: what is measured, and from when, is read before the figures. */}
              <p className="text-xs text-muted-foreground">{distancesFrom(page, instruments)}</p>
              {phone || fit === 'cards' ? (
                <GapCards
                  gaps={sorted}
                  selectedId={selectedId}
                  onSelect={onSelect}
                  instruments={instruments}
                  asOf={page.as_of}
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
                  openOnly={effective.status === 'open'}
                  narrow={fit === 'narrow'}
                  caption={`${effective.kind === 'cme' ? 'CME gaps' : 'Fair value gaps'}, ${NUMBER.format(sorted.length)} shown`}
                />
              )}
              <p className="px-1 text-xs text-muted-foreground">
                {NUMBER.format(page.gaps.length)} gaps
                {page.has_more &&
                  ` (newest ${NUMBER.format(page.gaps.length)} of ${NUMBER.format(page.total)}: narrow the filters to see older ones)`}
                .
                {effective.kind === 'cme' &&
                  ' A spot price (≈) is the CME price less the present difference between the two markets, so it is approximate.'}
              </p>
            </div>
          )}
        </QueryStates>
      </div>
    </div>
  )
}
