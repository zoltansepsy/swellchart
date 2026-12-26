import { useLayout } from '@/app/layout'
import { Hint } from '@/components/Hint'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { durationWords } from '@/features/gaps/format'
import { rateCell, type SurvivalSeries } from '@/features/gaps/stats/model'
import { label } from '@/features/help/terms'
import { formatClock } from '@/lib/format'
import type { FillRate, GapStatsGroup, Watermark } from '@/lib/gaps'

const HORIZONS = ['24h', '7d', '30d', '90d', 'to_date'] as const
const HEADS: Record<(typeof HORIZONS)[number], string> = {
  '24h': 'Within 24 hours',
  '7d': 'Within 7 days',
  '30d': 'Within 30 days',
  '90d': 'Within 90 days',
  to_date: 'So far',
}

const cases = (n: number) => `${n} ${label('cases')}`

function Rate({ rate }: { rate: FillRate }) {
  const cell = rateCell(rate)
  return (
    <span title={cell.title} className="flex flex-col">
      <span className="price">{cell.text}</span>
      {rate.rate === null && <span className="sr-only">not enough follow-up</span>}
      <span className="text-xs text-muted-foreground">{cases(cell.sample)}</span>
    </span>
  )
}

function median(g: GapStatsGroup): string {
  if (g.n === 0) return '—'
  return g.median_seconds === null ? 'not reached' : durationWords(g.median_seconds)
}

const untrackedText = (n: number) => `+${n} not tracked yet`

/** The phone's form of the table: one card per group, every share under its name. */
function RateCards({ series }: { series: SurvivalSeries[] }) {
  return (
    <ul className="flex flex-col gap-2">
      {series.map((s) => (
        <li key={s.key} className="flex flex-col gap-3 rounded-lg border bg-card p-3 text-sm">
          <h3 className="font-medium">{s.label}</h3>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
            <div>
              <dt className="text-xs text-muted-foreground">Gaps followed</dt>
              <dd className="price">{cases(s.group.n)}</dd>
              {s.group.untracked > 0 && (
                <dd className="text-xs text-muted-foreground">
                  {untrackedText(s.group.untracked)}
                </dd>
              )}
            </div>
            {HORIZONS.map((h) => {
              const rate = s.group.rates.find((r) => r.horizon === h)
              if (!rate) return null
              return (
                <div key={h}>
                  <dt className="text-xs text-muted-foreground">
                    {h === 'to_date' ? 'Filled so far' : `Filled ${HEADS[h].toLowerCase()}`}
                  </dt>
                  <dd>
                    <Rate rate={rate} />
                  </dd>
                </div>
              )
            })}
            <div>
              <dt className="text-xs text-muted-foreground">Median time to fill</dt>
              <dd className="price">{median(s.group)}</dd>
            </div>
          </dl>
        </li>
      ))}
    </ul>
  )
}

function RateTable({ series }: { series: SurvivalSeries[] }) {
  const head = 'px-1.5 align-bottom whitespace-normal text-right'
  return (
    <Table>
      <TableCaption className="sr-only">Share of gaps filled within each time</TableCaption>
      <TableHeader>
        <TableRow>
          <TableHead scope="col" className="sticky left-0 bg-background px-1.5 align-bottom">
            Group
          </TableHead>
          <TableHead scope="col" className={head}>
            Gaps followed
          </TableHead>
          {HORIZONS.map((h) => (
            <TableHead key={h} scope="col" className={head}>
              {HEADS[h]}
            </TableHead>
          ))}
          <TableHead scope="col" className={head}>
            Median time to fill
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {series.map((s) => (
          <TableRow key={s.key}>
            <TableCell className="sticky left-0 bg-background px-1.5 font-medium whitespace-normal">
              {s.label}
            </TableCell>
            <TableCell className="price px-1.5 text-right">
              {s.group.n}
              {s.group.untracked > 0 && (
                <span className="block text-xs whitespace-normal text-muted-foreground">
                  {untrackedText(s.group.untracked)}
                </span>
              )}
            </TableCell>
            {HORIZONS.map((h) => {
              const rate = s.group.rates.find((r) => r.horizon === h)
              return (
                <TableCell key={h} className="px-1.5 text-right">
                  {rate && <Rate rate={rate} />}
                </TableCell>
              )
            })}
            <TableCell className="price px-1.5 text-right whitespace-normal">
              {median(s.group)}
            </TableCell>
          </TableRow>
        ))}
      </TableBody>
    </Table>
  )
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
  const phone = useLayout().mode === 'phone'
  return (
    <div className="flex flex-col gap-2">
      {/* Outside the table, so that it wraps with the screen and is never cut. */}
      <p className="text-xs text-muted-foreground">
        Share of gaps filled within each time, with the cases it rests on.{' '}
        <Hint term="fill-rate" bare /> Gaps still open count as not yet filled for as long as they
        have existed (Kaplan–Meier fill rates).
      </p>
      {phone ? <RateCards series={series} /> : <RateTable series={series} />}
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
