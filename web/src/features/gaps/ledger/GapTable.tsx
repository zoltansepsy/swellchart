import { ArrowDown, ArrowUp, ArrowUpDown } from 'lucide-react'
import { useState } from 'react'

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
}

interface Column {
  id: LedgerColumn
  label: string
  /** The accessible name of the sort button: "Sort by distance". */
  name: string
  numeric?: boolean
  cmeOnly?: boolean
}

const COLUMNS: Column[] = [
  { id: 'market', label: 'Market', name: 'market' },
  { id: 'kind', label: 'Kind', name: 'kind' },
  { id: 'date', label: 'Date', name: 'date' },
  { id: 'level', label: 'Level', name: 'level', numeric: true },
  { id: 'spot', label: 'Spot ≈', name: 'spot level', numeric: true, cmeOnly: true },
  { id: 'distance', label: 'Distance', name: 'distance', numeric: true },
  { id: 'status', label: 'Status', name: 'status' },
  { id: 'fill', label: 'Fill', name: 'fill', numeric: true },
  { id: 'age', label: 'Age', name: 'age', numeric: true },
]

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
}: Props) {
  const [shown, setShown] = useState(PAGE_ROWS)
  const columns = COLUMNS.filter((c) => kind === 'cme' || !c.cmeOnly)
  const rows = gaps.slice(0, shown)
  const comfortable = density === 'comfortable'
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
                className={cn(c.numeric && 'text-right')}
              >
                <Button
                  variant="ghost"
                  size="xs"
                  className={cn('-mx-1.5', c.numeric && 'flex-row-reverse')}
                  aria-label={`Sort by ${c.name}`}
                  onClick={() => onSort(c.id)}
                >
                  {c.id === 'spot' ? (
                    <abbr
                      title="Basis-adjusted level: the CME level minus the current basis. Approximate, because the basis drifts."
                      className="no-underline"
                    >
                      {c.label}
                    </abbr>
                  ) : c.id === 'level' && kind === 'cme' ? (
                    'CME level'
                  ) : (
                    c.label
                  )}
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
                <TableCell className={cn(!comfortable && 'py-1')}>
                  {symbol}
                  {kind === 'fvg' && venue && (
                    <span className="ml-1 text-muted-foreground">{venue}</span>
                  )}
                </TableCell>
                <TableCell className={cn(!comfortable && 'py-1')}>
                  <KindBadge gap={g} />
                </TableCell>
                <TableCell className={cn(!comfortable && 'py-1')}>
                  <button
                    type="button"
                    aria-label={gapTitle(g, instruments)}
                    aria-current={selected ? 'true' : undefined}
                    onClick={() => onSelect(g)}
                    className="text-left outline-none after:absolute after:inset-0 focus-visible:after:ring-2 focus-visible:after:ring-ring/60 focus-visible:after:ring-inset"
                  >
                    {formatGapDate(g.formed_at)}
                    {comfortable && (
                      <span className="ml-1 text-muted-foreground">
                        {formatGapTime(g.formed_at)}
                      </span>
                    )}
                  </button>
                </TableCell>
                <TableCell className={cn('price text-right', !comfortable && 'py-1')}>
                  {formatPrice(g.fill_target, decimals)}
                </TableCell>
                {kind === 'cme' && (
                  <TableCell className={cn('price text-right', !comfortable && 'py-1')}>
                    {g.spot_equivalent ? (
                      `≈ ${formatPrice(g.spot_equivalent.fill_target, decimals)}`
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                )}
                <TableCell className={cn('price text-right', !comfortable && 'py-1')}>
                  <DistanceCell gap={g} />
                </TableCell>
                <TableCell className={cn(!comfortable && 'py-1')}>
                  <StatusLabel gap={g} />
                </TableCell>
                <TableCell className={cn('price text-right', !comfortable && 'py-1')}>
                  <FillCell gap={g} />
                </TableCell>
                <TableCell className={cn('price text-right', !comfortable && 'py-1')}>
                  {formatDuration(g.age_seconds)}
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
