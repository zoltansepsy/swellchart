import { useState } from 'react'

import { useLayout } from '@/app/layout'
import { ErrorState } from '@/components/ErrorState'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useCurveTrades } from '@/features/backtests/api'
import { buildCurve, byYear, type CurveFilter } from '@/features/backtests/report/curve'
import { RCurveChart } from '@/features/backtests/report/RCurveChart'
import { TIMEFRAME_ORDER } from '@/features/backtests/startForm'
import { candleName, TIMES_RISK } from '@/features/backtests/words'
import { label } from '@/features/help/terms'
import { rText, type BacktestReport } from '@/lib/backtests'
import { TEST_START } from '@/lib/calibration'
import { SETUP_NAMES, type SetupType } from '@/lib/plans'

const TEST_YEAR = Number(TEST_START.slice(0, 4))

export function Picker({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: string
  onChange: (value: string) => void
  options: { value: string; label: string }[]
}) {
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="text-muted-foreground">{label}</span>
      <Select value={value} onValueChange={onChange}>
        <SelectTrigger size="sm" aria-label={label}>
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          {options.map((o) => (
            <SelectItem key={o.value} value={o.value}>
              {o.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  )
}

export function RCurve({ runId, report }: { runId: number; report: BacktestReport }) {
  const trades = useCurveTrades(runId, true)
  const phone = useLayout().mode === 'phone'
  const [filter, setFilter] = useState<CurveFilter>({ setup: 'all', timeframe: 'all' })
  const height = phone ? 220 : 280
  const { start, end } = report.range
  const setups = (Object.keys(SETUP_NAMES) as SetupType[]).filter((s) => report.plans.by_setup[s])
  const timeframes = TIMEFRAME_ORDER.filter((tf) => report.plans.by_timeframe[tf])
  const points = trades.data ? buildCurve(trades.data, filter) : []
  // Exits can lie past the range, and so in the test years when the range does not.
  const until = Math.max(Date.parse(end), points.at(-1)?.t ?? 0)

  return (
    <section aria-labelledby="curve-heading" className="flex flex-col gap-2">
      <h2 id="curve-heading" className="text-base font-medium">
        Running total over time
      </h2>
      <div className="flex flex-wrap gap-3">
        <Picker
          label={label('setup')}
          value={filter.setup}
          onChange={(setup) => setFilter((f) => ({ ...f, setup: setup as CurveFilter['setup'] }))}
          options={[
            { value: 'all', label: 'All' },
            ...setups.map((s) => ({ value: s, label: SETUP_NAMES[s] })),
          ]}
        />
        <Picker
          label={label('timeframe')}
          value={filter.timeframe}
          onChange={(tf) => setFilter((f) => ({ ...f, timeframe: tf as CurveFilter['timeframe'] }))}
          options={[
            { value: 'all', label: 'All' },
            ...timeframes.map((tf) => ({ value: tf, label: candleName(tf) })),
          ]}
        />
      </div>
      {trades.isPending ? (
        <div role="status" aria-label="Loading the curve">
          <Skeleton className="w-full" style={{ height }} />
        </div>
      ) : trades.isError && !trades.data ? (
        <ErrorState
          compact
          error={trades.error}
          retrying={trades.isFetching}
          onRetry={() => void trades.refetch()}
        />
      ) : !points.length ? (
        <p className="text-sm text-muted-foreground">
          {filter.setup === 'all' && filter.timeframe === 'all'
            ? 'No closed trades, so there is no curve. Test a longer range, or look at your plan filters in Settings.'
            : 'No closed trades for this choice. Choose “All” to see the others.'}
        </p>
      ) : (
        <>
          <RCurveChart
            points={points}
            start={start}
            end={end}
            missingMonths={report.coverage.flatMap((y) => y.missing_months)}
            height={height}
          />
          <p className="text-xs text-muted-foreground">
            {Date.parse(start) >= Date.parse(TEST_START)
              ? 'All of this run lies in the test years (2025 on).'
              : until > Date.parse(TEST_START)
                ? 'Calibrations are fitted on what was resolved before 2025 and judged on 2025 on. Results on both sides are shown; do not tune on the right side.'
                : ''}
            {points.some((p) => p.proxy) &&
              ' Dashed: plans priced on the spot series, before the perpetual’s history.'}
          </p>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead scope="col">Period</TableHead>
                <TableHead scope="col" className="text-right whitespace-normal">
                  Closed trades
                </TableHead>
                <TableHead scope="col" className="text-right whitespace-normal">
                  Result in year, {TIMES_RISK}
                </TableHead>
                <TableHead scope="col" className="text-right whitespace-normal">
                  Running total, {TIMES_RISK}
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {byYear(points).map((y) => (
                <TableRow key={y.year}>
                  <TableHead scope="row" className="price font-normal">
                    Year {y.year}
                    {y.year >= TEST_YEAR && (
                      <span className="ml-1.5 text-xs text-muted-foreground">test</span>
                    )}
                  </TableHead>
                  <TableCell className="price text-right">{y.closed}</TableCell>
                  <TableCell className="price text-right">{rText(y.r)}</TableCell>
                  <TableCell className="price text-right">{rText(y.total)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </>
      )}
    </section>
  )
}
