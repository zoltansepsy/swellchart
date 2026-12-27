import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import { useState } from 'react'

import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import {
  decimalsFor,
  formatGapDate,
  formatGapTime,
  formatDuration,
  gapTitle,
  marketLabel,
} from '@/features/gaps/format'
import { label, type TermKey } from '@/features/help/terms'
import { plainName } from '@/features/instruments/instruments'
import { DistanceCell, FillCell, KindBadge, StatusLabel } from '@/features/gaps/ledger/parts'
import type { LedgerColumn, LedgerKind, LedgerSort } from '@/features/gaps/ledger/model'
import { formatPrice } from '@/lib/format'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'

export const PAGE_ROWS = 100

interface Props {
  gaps: readonly Gap[]
  kind: LedgerKind
  density: 'compact' | 'comfortable'
  sort: LedgerSort
  onSort: (column: LedgerColumn) => void
  selectedId: string | null
  onSelect: (gap: Gap) => void
  instruments: readonly Instrument[]
  caption: string
  /** Only open and partly filled gaps: then the age is how long each has been open. */
  openOnly: boolean
  /** Too little room for the full table: see `listFit`. */
  narrow?: boolean
}

interface Column {
  id: LedgerColumn
  label: string
  term?: TermKey
  numeric?: boolean
}

function columnsFor(kind: LedgerKind, openOnly: boolean): Column[] {
  const cme = kind === 'cme'
  // "Fills at" stays on one line where the head wraps.
  const fills = label('fills-at').replace(' ', '\u00a0')
  return [
    { id: 'market', label: 'Market' },
    // A fair value gap has no kind but its candle length, which is what the cells show.
    cme
      ? { id: 'kind', label: label('gap-kind'), term: 'gap-kind' }
      : { id: 'kind', label: label('timeframe'), term: 'timeframe' },
    { id: 'date', label: 'Date' },
    {
      id: 'level',
      label: cme ? `${fills}, CME` : fills,
      term: 'fills-at',
      numeric: true,
    },
    ...(cme
      ? [
          {
            id: 'spot' as const,
            label: `${fills}, spot`,
            term: 'approx' as const,
            numeric: true,
          },
        ]
      : []),
    { id: 'distance', label: label('away'), term: 'away', numeric: true },
    { id: 'status', label: 'Status' },
    { id: 'fill', label: label('filled'), term: 'filled', numeric: true },
    {
      id: 'age',
      label: openOnly ? label('gap-age') : 'Appeared',
      term: 'gap-age',
      numeric: true,
    },
  ]
}

function ariaSort(sort: LedgerSort, id: LedgerColumn) {
  if (sort.column !== id) return 'none' as const
  return sort.dir === 'asc' ? ('ascending' as const) : ('descending' as const)
}

export function GapTable({
  gaps,
  kind,
  density,
  sort,
  onSort,
  selectedId,
  onSelect,
  instruments,
  caption,
  openOnly,
  narrow = false,
}: Props) {
  const [shown, setShown] = useState(PAGE_ROWS)
  const columns = columnsFor(kind, openOnly)
  const rows = gaps.slice(0, shown)
  const comfortable = density === 'comfortable'
  // Cells of words and of figures: tighter in the narrow table, where the words may wrap.
  const pad = cn(!comfortable && 'py-1', narrow && 'px-1')
  const words = cn(pad, narrow && 'whitespace-normal')
  const figure = cn('price text-right', pad)
  return (
    <>
      <Table>
        <TableCaption className="sr-only">{caption}</TableCaption>
        <TableHeader className="sticky top-0 z-10 bg-card">
          <TableRow>
            {columns.map((c) => (
              <TableHead
                key={c.id}
                scope="col"
                aria-sort={ariaSort(sort, c.id)}
                className={cn(
                  'align-bottom whitespace-normal',
                  // Room at the end for the touch area of the last column's "?".
                  narrow ? 'px-1 last:pr-4' : 'px-1.5',
                  c.numeric && 'text-right',
                )}
              >
                <span className={cn('flex items-center gap-1', c.numeric && 'justify-end')}>
                  <Button
                    variant="ghost"
                    size="xs"
                    className={cn(
                      'h-auto min-h-6 shrink whitespace-normal',
                      // Never wider than the cell's padding, or the table runs over its room.
                      narrow ? '-mx-1 px-1' : '-mx-1.5',
                      c.numeric && 'flex-row-reverse text-right',
                    )}
                    // The visible label is in the name (WCAG 2.5.3): "Sort by fills at, cme".
                    aria-label={`Sort by ${c.label.toLowerCase()}`}
                    onClick={() => onSort(c.id)}
                  >
                    {c.label}
                    {sort.column === c.id ? (
                      sort.dir === 'asc' ? (
                        <ArrowUp aria-hidden />
                      ) : (
                        <ArrowDown aria-hidden />
                      )
                    ) : (
                      <ArrowUpDown aria-hidden className="opacity-40" />
                    )}
                  </Button>
                  {c.term && <Hint term={c.term} name={c.label} bare />}
                </span>
              </TableHead>
            ))}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((g) => {
            const id = String(g.id)
            const selected = id === selectedId
            const decimals = decimalsFor(g.instrument, instruments)
            const { symbol, venue } = marketLabel(g.instrument, instruments)
            return (
              <TableRow
                key={id}
                className={cn('relative', selected && 'bg-accent hover:bg-accent')}
              >
                <TableCell className={words}>
                  {plainName(symbol)}
                  {kind === 'fvg' && venue && (
                    <span className="ml-1 text-muted-foreground">{venue}</span>
                  )}
                </TableCell>
                <TableCell className={cn(words, narrow && '[&>span]:flex-wrap')}>
                  <KindBadge gap={g} />
                </TableCell>
                <TableCell className={words}>
                  <button
                    type="button"
                    aria-label={gapTitle(g, instruments)}
                    aria-current={selected ? 'true' : undefined}
                    onClick={() => onSelect(g)}
                    className="text-left outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring/60 focus-visible:after:ring-inset"
                  >
                    {formatGapDate(g.formed_at)}
                    {comfortable && !narrow && (
                      <span className="ml-1 text-muted-foreground">
                        {formatGapTime(g.formed_at)}
                      </span>
                    )}
                  </button>
                </TableCell>
                <TableCell className={figure}>{formatPrice(g.fill_target, decimals)}</TableCell>
                {kind === 'cme' && (
                  <TableCell className={figure}>
                    {g.spot_equivalent ? (
                      `≈ ${formatPrice(g.spot_equivalent.fill_target, decimals)}`
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                )}
                <TableCell className={figure}>
                  <DistanceCell gap={g} />
                </TableCell>
                <TableCell className={words}>
                  <StatusLabel gap={g} />
                </TableCell>
                <TableCell className={figure}>
                  <FillCell gap={g} bar={!narrow} />
                </TableCell>
                <TableCell className={figure}>
                  {formatDuration(g.age_seconds)}
                  {(!openOnly || !g.tracked) && ' ago'}
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
      {gaps.length > shown && (
        <div className="flex justify-center p-2">
          <Button variant="outline" size="sm" onClick={() => setShown((n) => n + PAGE_ROWS)}>
            Show {PAGE_ROWS} more
          </Button>
        </div>
      )}
    </>
  )
}
