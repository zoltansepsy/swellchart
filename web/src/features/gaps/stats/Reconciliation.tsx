import { useQueryClient } from '@tanstack/react-query'
import { Check, CircleSlash, Minus, X, type LucideIcon } from 'lucide-react'
import { Fragment, useId, useState, type ReactNode } from 'react'

import { useLayout } from '@/app/layout'
import { Button } from '@/components/ui/button'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { prefetchGapWeek, selectGap } from '@/features/gaps/api'
import { formatGapDate } from '@/features/gaps/format'
import { formatPct, formatPrice } from '@/lib/format'
import type { Gap, Reconciliation as Report, SeedRow, UnmatchedReason } from '@/lib/gaps'
import { cn } from '@/lib/utils'

const REASON: Record<UnmatchedReason, string> = {
  no_history: 'no data that far back',
  no_break: 'no weekend break in the data',
  no_gap: 'the break left no gap',
  outside_tolerance: 'nearest gap is outside the tolerance',
}

function verdictOf(row: SeedRow): {
  label: string
  icon: LucideIcon
  className?: string
  note?: string
} {
  if (!row.matched) {
    return {
      label: 'Unmatched',
      icon: CircleSlash,
      className: 'text-muted-foreground',
      note: row.reason ? REASON[row.reason] : undefined,
    }
  }
  if (row.agrees === true) return { label: 'Agrees', icon: Check }
  if (row.agrees === false) return { label: 'Disagrees', icon: X, className: 'text-warning' }
  return { label: 'No verdict', icon: Minus, className: 'text-muted-foreground' }
}

function Verdict({ row }: { row: SeedRow }) {
  const v = verdictOf(row)
  return (
    <span className={cn('inline-flex flex-col', v.className)}>
      <span className="inline-flex items-center gap-1">
        <v.icon className="size-3.5" aria-hidden />
        {v.label}
      </span>
      {v.note && <span className="text-xs text-muted-foreground">{v.note}</span>}
    </span>
  )
}

function Chip({ label, value }: { label: string; value: number }) {
  return (
    <li className="rounded-full border px-2.5 py-0.5 text-xs">
      <span className="price">{value}</span> <span className="text-muted-foreground">{label}</span>
    </li>
  )
}

const DECIMALS = 0

function onList(row: SeedRow): string {
  if (row.seed.status_on_list === 'open') return 'Open'
  return row.seed.marked_invalid ? 'Filled (marked invalid)' : 'Filled'
}

const matchedGap = (row: SeedRow) =>
  row.matched
    ? `${formatGapDate(row.matched.formed_at, 'UTC')} · ${formatPrice(row.matched.fill_target, DECIMALS)}`
    : '—'

const difference = (row: SeedRow) =>
  row.distance_pct === null ? '—' : formatPct(row.distance_pct * 100)

function computed(row: SeedRow): string {
  if (!row.matched) return '—'
  if (!row.matched.tracked) return 'Untracked'
  const { status } = row.matched
  return status === 'partial' ? 'Partly filled' : status.charAt(0).toUpperCase() + status.slice(1)
}

function Named({ name, children }: { name: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-xs text-muted-foreground">{name}</dt>
      <dd className="break-words">{children}</dd>
    </div>
  )
}

function Explanation({ row, id }: { row: SeedRow; id?: string }) {
  return (
    <div id={id}>
      <p className="text-sm">{row.explanation}</p>
      {row.hints.length > 0 && (
        <ul className="mt-1 list-disc pl-5 text-sm text-muted-foreground">
          {row.hints.map((h) => (
            <li key={h}>{h}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** The seed list check: each level from the trading contact against the computed ledger. */
export function Reconciliation({ report }: { report: Report }) {
  const client = useQueryClient()
  const [open, setOpen] = useState<ReadonlySet<number>>(new Set())
  const baseId = useId()
  const s = report.summary
  // Eight columns need a desktop: narrower, the verdict was cut off.
  const wide = useLayout().mode === 'desktop'

  const toggle = (i: number) =>
    setOpen((cur) => {
      const next = new Set(cur)
      if (!next.delete(i)) next.add(i)
      return next
    })

  const [failed, setFailed] = useState(false)
  const showGap = async (row: SeedRow) => {
    if (!row.matched) return
    setFailed(false)
    let page
    try {
      page = await prefetchGapWeek(client, report.instrument, row.week_start, row.week_end)
    } catch {
      setFailed(true)
      return
    }
    const found = page.gaps.find((g) => g.id === row.matched!.id)
    const m = row.matched
    // Not in the page: select by id; the inspector looks it up.
    const gap: Gap =
      found ??
      ({
        id: m.id,
        instrument: report.instrument,
        kind: m.kind,
        tier: m.tier,
        tf: null,
        source: 'computed',
        formed_at: m.formed_at,
        direction: m.direction,
        zone_low: m.zone_low,
        zone_high: m.zone_high,
        fill_target: m.fill_target,
        contract_symbol: m.contract_symbol,
        basis_at_formation: null,
        status: m.status,
        fill_pct: m.fill_pct,
        filled_at: m.filled_at,
        max_excursion: null,
        hidden: false,
        notes: null,
        tracked: m.tracked,
        size_pct: null,
        size_bucket: null,
        age_seconds: 0,
        time_to_fill_seconds: null,
        distance_pct: null,
        spot_equivalent: null,
      } satisfies Gap)
    selectGap(client, gap)
  }

  const actions = (row: SeedRow, i: number) => {
    const expanded = open.has(i)
    const day = formatGapDate(row.seed.reopen_date, 'UTC')
    return (
      <>
        <Button
          variant="ghost"
          size="xs"
          aria-expanded={expanded}
          aria-controls={expanded ? `${baseId}-d${i}` : undefined}
          aria-label={`Details for the ${day} level`}
          onClick={() => toggle(i)}
        >
          Details
        </Button>
        {row.matched && (
          <Button
            variant="ghost"
            size="xs"
            aria-label={`Show gap of the ${day} level`}
            onClick={() => void showGap(row)}
          >
            Show gap
          </Button>
        )}
      </>
    )
  }

  return (
    <section aria-labelledby={`${baseId}-h`} className="flex flex-col gap-3">
      <h2 id={`${baseId}-h`} className="text-base font-medium">
        Seed list check
      </h2>
      <p className="max-w-prose text-sm text-muted-foreground">
        {s.seeds} BTC CME gap levels from a trading contact, each matched to the computed gap of the
        same week whose fill target is nearest, within ±{+(report.tolerance_pct * 100).toFixed(2)}%.
      </p>
      <ul aria-label="Summary" className="flex flex-wrap gap-2">
        <Chip label="matched" value={s.matched} />
        <Chip label="agree" value={s.agree} />
        <Chip label="disagree" value={s.disagree} />
        <Chip label="no verdict" value={s.no_verdict} />
        <Chip label="unmatched" value={s.unmatched} />
      </ul>
      {failed && (
        <p role="alert" className="text-sm text-destructive">
          Could not load that gap. Try again.
        </p>
      )}
      {wide ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead scope="col">List date</TableHead>
              <TableHead scope="col" className="text-right">
                Level on the list
              </TableHead>
              <TableHead scope="col">On the list</TableHead>
              <TableHead scope="col">Matched gap</TableHead>
              <TableHead scope="col" className="text-right">
                Level difference
              </TableHead>
              <TableHead scope="col">Computed</TableHead>
              <TableHead scope="col">Verdict</TableHead>
              <TableHead scope="col">
                <span className="sr-only">Actions</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {report.rows.map((row, i) => {
              const expanded = open.has(i)
              const detailId = `${baseId}-d${i}`
              return (
                <Fragment key={`${row.seed.reopen_date}-${row.seed.level}`}>
                  <TableRow>
                    <TableCell>{formatGapDate(row.seed.reopen_date, 'UTC')}</TableCell>
                    <TableCell className="price text-right">
                      {formatPrice(row.seed.level, DECIMALS)}
                    </TableCell>
                    <TableCell>{onList(row)}</TableCell>
                    <TableCell className="price">{matchedGap(row)}</TableCell>
                    <TableCell className="price text-right">{difference(row)}</TableCell>
                    <TableCell>{computed(row)}</TableCell>
                    <TableCell>
                      <Verdict row={row} />
                    </TableCell>
                    <TableCell className="whitespace-nowrap">{actions(row, i)}</TableCell>
                  </TableRow>
                  {expanded && (
                    <TableRow id={detailId}>
                      <TableCell colSpan={8} className="whitespace-normal bg-muted/30">
                        <Explanation row={row} />
                      </TableCell>
                    </TableRow>
                  )}
                </Fragment>
              )
            })}
          </TableBody>
        </Table>
      ) : (
        <ul className="grid gap-2 sm:grid-cols-2">
          {report.rows.map((row, i) => (
            <li
              key={`${row.seed.reopen_date}-${row.seed.level}`}
              className="flex flex-col gap-3 rounded-lg border bg-card p-3 text-sm"
            >
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3">
                <Named name="List date">{formatGapDate(row.seed.reopen_date, 'UTC')}</Named>
                <Named name="Level on the list">{formatPrice(row.seed.level, DECIMALS)}</Named>
                <Named name="On the list">{onList(row)}</Named>
                <Named name="Matched gap">{matchedGap(row)}</Named>
                <Named name="Level difference">{difference(row)}</Named>
                <Named name="Computed">{computed(row)}</Named>
                <Named name="Verdict">
                  <Verdict row={row} />
                </Named>
              </dl>
              <div className="flex flex-wrap gap-1">{actions(row, i)}</div>
              {open.has(i) && <Explanation id={`${baseId}-d${i}`} row={row} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}
