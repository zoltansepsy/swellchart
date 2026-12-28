import { useState } from 'react'

import { bucketRows, COUNT_COLUMNS, timeframeRows } from '@/features/backtests/report/columns'
import { Toggle } from '@/features/backtests/report/PlanTables'
import { StatsTable } from '@/features/backtests/report/StatsTable'
import { label } from '@/features/help/terms'
import type { ScenarioGroups } from '@/lib/backtests'

export function CountStats({ scenarios }: { scenarios: ScenarioGroups }) {
  const [by, setBy] = useState<'timeframe' | 'likelihood'>('timeframe')
  const groups =
    by === 'timeframe' ? timeframeRows(scenarios.by_timeframe) : bucketRows(scenarios.by_confidence)
  return (
    <section aria-labelledby="counts-heading" className="flex flex-col gap-2">
      <h2 id="counts-heading" className="text-base font-medium">
        Wave counts
      </h2>
      <Toggle
        label="Group counts by"
        value={by}
        onChange={setBy}
        options={[
          ['timeframe', label('timeframe')],
          ['likelihood', label('ranking')],
        ]}
      />
      <StatsTable
        caption="Counts by group"
        head={label(by === 'timeframe' ? 'timeframe' : 'ranking')}
        columns={COUNT_COLUMNS}
        rows={[{ id: 'all', label: 'All counts', data: scenarios.all }, ...groups]}
      />
      <p className="text-xs text-muted-foreground">
        Shares are of resolved counts. A count can reach its first target and be invalidated later,
        so they can add up to more than 100%. Neither: left the list, replaced or dropped, with
        neither recorded. Its level may have broken afterwards. The figures above under
        “Reliability” follow a count by price after it left the list, so they differ from these.
      </p>
    </section>
  )
}
