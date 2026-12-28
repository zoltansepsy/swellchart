import { Rate } from '@/features/backtests/report/Rate'
import type { Column, Row } from '@/features/backtests/report/StatsTable'
import { TIMEFRAME_ORDER } from '@/features/backtests/startForm'
import { candleName, TIMES_RISK } from '@/features/backtests/words'
import { label } from '@/features/help/terms'
import {
  bucketText,
  durationText,
  rText,
  type PlanStats,
  type ScenarioStats,
} from '@/lib/backtests'

export const PLAN_COLUMNS: Column<PlanStats>[] = [
  {
    key: 'plans',
    header: 'Plans',
    term: 'plan',
    cell: (s) => (
      <span className="inline-flex flex-col">
        <span>{s.plans.toLocaleString('en-US')}</span>
        <span className="text-xs text-muted-foreground">
          {s.plans_per_month.toFixed(1)} a month
        </span>
      </span>
    ),
  },
  {
    key: 'closed',
    header: 'Closed trades',
    short: 'Closed',
    cell: (s) => s.closed.toLocaleString('en-US'),
  },
  {
    key: 'win',
    header: label('won'),
    short: 'Won',
    term: 'won',
    cell: (s) => <Rate share={s.win_rate} n={s.closed} />,
  },
  {
    key: 'expectancy',
    header: `${label('result-per-plan')}, ${TIMES_RISK}`,
    short: 'Per plan',
    term: 'result-per-plan',
    cell: (s) => rText(s.expectancy_r),
  },
  {
    key: 'per-trade',
    header: `${label('average-result')}, ${TIMES_RISK}`,
    short: 'Per trade',
    term: 'average-result',
    cell: (s) => rText(s.avg_r),
  },
  {
    key: 'average',
    header: `Average win / loss, ${TIMES_RISK}`,
    short: 'Win / loss',
    cell: (s) => `${rText(s.avg_win_r)} / ${rText(s.avg_loss_r)}`,
  },
  {
    key: 'total',
    header: `Total result, ${TIMES_RISK}`,
    short: 'Total',
    cell: (s) => (s.closed ? rText(s.total_r) : '—'),
  },
  {
    key: 'drop',
    header: `${label('worst-drop')}, ${TIMES_RISK}`,
    short: 'Worst drop',
    term: 'worst-drop',
    cell: (s) => (s.closed ? rText(-s.max_drawdown_r) : '—'),
  },
  {
    key: 'time',
    header: `${label('time-in-trade')}, median`,
    short: 'Median time',
    term: 'time-in-trade',
    cell: (s) =>
      s.median_hours_in_trade === null ? '—' : durationText(s.median_hours_in_trade * 3600),
  },
]

const shareCell = (share: number | null, count: number, resolved: number, what: string) => (
  <span className="inline-flex flex-col">
    <Rate share={share} n={resolved} />
    <span className="text-xs text-muted-foreground">
      {count.toLocaleString('en-US')} {what}
    </span>
  </span>
)

export const COUNT_COLUMNS: Column<ScenarioStats>[] = [
  { key: 'counts', header: 'Counts', cell: (s) => s.scenarios.toLocaleString('en-US') },
  { key: 'resolved', header: 'Resolved', cell: (s) => s.resolved.toLocaleString('en-US') },
  {
    key: 'target',
    header: 'Target 1 reached first',
    term: 'target',
    cell: (s) => shareCell(s.share_target_first, s.target_first, s.resolved, 'reached it'),
  },
  {
    key: 'invalidated',
    header: 'Invalidated',
    term: 'invalid',
    cell: (s) => shareCell(s.share_invalidated, s.invalidated, s.resolved, 'invalidated'),
  },
  { key: 'neither', header: 'Neither', cell: (s) => s.neither.toLocaleString('en-US') },
  { key: 'superseded', header: 'Replaced', cell: (s) => s.superseded.toLocaleString('en-US') },
  { key: 'dropped', header: 'Dropped', cell: (s) => s.dropped.toLocaleString('en-US') },
  { key: 'open', header: 'Still open', cell: (s) => s.unresolved.toLocaleString('en-US') },
]

const lowerBound = (label: string) =>
  label.startsWith('<') ? -1 : Number(label.startsWith('>=') ? label.slice(2) : label.split('-')[0])

/** Likelihood groups, lowest first. */
export function bucketRows<T>(groups: Record<string, T> | undefined, prefix = ''): Row<T>[] {
  return Object.entries(groups ?? {})
    .sort(([a], [b]) => lowerBound(a) - lowerBound(b))
    .map(([label, data]) => ({ id: `${prefix}${label}`, label: bucketText(label), data }))
}

export function timeframeRows<T>(groups: Partial<Record<string, T>>): Row<T>[] {
  return TIMEFRAME_ORDER.flatMap((tf) => {
    const data = groups[tf]
    return data ? [{ id: tf, label: candleName(tf), data }] : []
  })
}
