import { useState } from 'react'

import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { label as termLabel } from '@/features/help/terms'
import { bucketRows, PLAN_COLUMNS, timeframeRows } from '@/features/backtests/report/columns'
import { StatsTable, type Row } from '@/features/backtests/report/StatsTable'
import { TIMES_RISK } from '@/features/backtests/words'
import type { PlanGroups, PlanStats } from '@/lib/backtests'
import { SETUP_NAMES, type SetupType } from '@/lib/plans'

export function Toggle<T extends string>({
  label,
  value,
  onChange,
  options,
}: {
  label: string
  value: T
  onChange: (value: T) => void
  options: [T, string][]
}) {
  return (
    <ToggleGroup
      type="single"
      variant="outline"
      size="sm"
      aria-label={label}
      className="flex-wrap"
      value={value}
      onValueChange={(next: string) => next && onChange(next as T)}
    >
      {options.map(([v, text]) => (
        <ToggleGroupItem key={v} value={v}>
          {text}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

type Grouping = 'setup' | 'likelihood' | 'timeframe'

function rows(plans: PlanGroups, by: Grouping): Row<PlanStats>[] {
  if (by === 'likelihood') return bucketRows(plans.by_confidence)
  if (by === 'timeframe') return timeframeRows(plans.by_timeframe)
  const known = Object.keys(SETUP_NAMES) as SetupType[]
  const keys = Object.keys(plans.by_setup) as SetupType[]
  // Setup types grow: an unknown one is listed last, by its key.
  return [...known.filter((k) => keys.includes(k)), ...keys.filter((k) => !known.includes(k))].map(
    (key) => ({
      id: key,
      label: SETUP_NAMES[key] ?? key,
      data: plans.by_setup[key]!,
      children: bucketRows(plans.by_setup_and_confidence[key], `${key}:`),
    }),
  )
}

export function PlanTables({ plans }: { plans: PlanGroups }) {
  const [by, setBy] = useState<Grouping>('setup')
  return (
    <section aria-labelledby="plans-heading" className="flex flex-col gap-2">
      <h2 id="plans-heading" className="text-base font-medium">
        Plans
      </h2>
      <Toggle
        label="Group plans by"
        value={by}
        onChange={setBy}
        options={[
          ['setup', termLabel('setup')],
          ['likelihood', termLabel('ranking')],
          ['timeframe', termLabel('timeframe')],
        ]}
      />
      <p className="text-xs text-muted-foreground">
        Results in {TIMES_RISK} (times what a trade risked): 2 means twice that was won.
      </p>
      <StatsTable
        caption="Plans by group"
        head={termLabel(by === 'setup' ? 'setup' : by === 'likelihood' ? 'ranking' : 'timeframe')}
        columns={PLAN_COLUMNS}
        rows={[{ id: 'all', label: 'All plans', data: plans.all }, ...rows(plans, by)]}
      />
      <p className="text-xs text-muted-foreground">
        Share won: of the closed trades, those that reached target 1 before the stop. Win / loss:
        the average result of those, and of the trades that hit the stop. Result per plan: a plan
        that never filled counts as 0, open and unknown ones are left out. Worst drop: the largest
        fall of the running total, in the order trades closed. “few”: fewer than 30 cases.
      </p>
    </section>
  )
}
