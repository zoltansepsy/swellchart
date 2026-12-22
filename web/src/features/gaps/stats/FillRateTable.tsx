import { formatClock } from '@/lib/format'
import type { Watermark } from '@/lib/gaps'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { formatDuration } from '@/features/gaps/format'
import { rateCell, type SurvivalSeries } from '@/features/gaps/stats/model'

const HORIZONS = ['24h', '7d', '30d', '90d', 'to_date'] as const
const HEADS: Record<(typeof HORIZONS)[number], string> = {
  '24h': '24 h',
  '7d': '7 d',
  '30d': '30 d',
  '90d': '90 d',
  to_date: 'To date',
}

export function FillRateTable({
  series,
  untracked,
  trackedUntil,
  marketName,
}: {
  series: SurvivalSeries[]
  untracked: number
  /** Only the markets of the population shown. */
  trackedUntil: Watermark[]
  marketName: (instrument: string) => string
}) {
  return (
    <div className="flex flex-col gap-2">
      <Table>
        <TableCaption className="mb-2 text-left text-xs text-muted-foreground">
          Kaplan–Meier fill rates: open gaps count as not yet filled up to their age. Under each
          rate, the gaps it rests on.
        </TableCaption>
        <TableHeader>
          <TableRow>
            <TableHead scope="col" className="sticky left-0 bg-background">
              Group
            </TableHead>
            <TableHead scope="col" className="text-right">
              n
            </TableHead>
            {HORIZONS.map((h) => (
              <TableHead key={h} scope="col" className="text-right">
                {HEADS[h]}
              </TableHead>
            ))}
            <TableHead scope="col" className="text-right">
              Median
            </TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {series.map((s) => (
            <TableRow key={s.key}>
              <TableCell className="sticky left-0 bg-background font-medium">{s.label}</TableCell>
              <TableCell className="price text-right">
                {s.group.n}
                {s.group.untracked > 0 && (
                  <span className="block text-xs text-muted-foreground">
                    +{s.group.untracked} untracked
                  </span>
                )}
              </TableCell>
              {HORIZONS.map((h) => {
                const rate = s.group.rates.find((r) => r.horizon === h)
                if (!rate) return <TableCell key={h} />
                const cell = rateCell(rate)
                return (
                  <TableCell key={h} className="price text-right" title={cell.title}>
                    {cell.text}
                    {rate.rate === null && <span className="sr-only">not enough follow-up</span>}
                    <span className="block text-xs text-muted-foreground">n {cell.sample}</span>
                  </TableCell>
                )
              })}
              <TableCell className="price text-right">
                {s.group.n === 0 ? (
                  <span className="text-muted-foreground">—</span>
                ) : s.group.median_seconds === null ? (
                  <span className="text-muted-foreground">not reached</span>
                ) : (
                  formatDuration(s.group.median_seconds)
                )}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
      <div className="flex flex-col gap-0.5 text-xs text-muted-foreground">
        {untracked > 0 && <p>{untracked} gaps are not tracked yet and are left out.</p>}
        {trackedUntil.map((w) => (
          <p key={w.instrument}>
            Fill state as of {formatClock(w.tracked_until)}
            {trackedUntil.length > 1 && ` (${marketName(w.instrument)})`}
          </p>
        ))}
        <p>
          Computed from this app&apos;s own ledger. Fill-rate figures that circulate online are
          unverified.
        </p>
      </div>
    </div>
  )
}
