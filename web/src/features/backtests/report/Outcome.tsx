import { useState } from 'react'

import { Hint } from '@/components/Hint'

import { Toggle } from '@/features/backtests/report/PlanTables'
import { Picker } from '@/features/backtests/report/RCurve'
import { ReliabilityChart } from '@/features/backtests/report/ReliabilityChart'
import { TIMEFRAME_ORDER } from '@/features/backtests/startForm'
import { countText, type BacktestReport } from '@/lib/backtests'
import type { CalibrationBasis } from '@/lib/calibration'
import type { Timeframe } from '@/lib/contract'
import { exclusionText } from '@/features/backtests/report/exclusions'
import { candleName } from '@/features/backtests/words'
import { label } from '@/features/help/terms'

const TEXT: Record<CalibrationBasis, { about: string; xLabel: string }> = {
  counts: {
    about:
      'How often wave counts that were first shown with a share of the ranking reached their first target before price broke the count.',
    xLabel: 'Share of the ranking when first shown',
  },
  plans: {
    about:
      'How often plans made with a share of the ranking reached the first target before the stop.',
    xLabel: 'Share of the ranking when made',
  },
}

export function Outcome({ report }: { report: BacktestReport }) {
  const [basis, setBasis] = useState<CalibrationBasis>('counts')
  const [timeframe, setTimeframe] = useState<Timeframe | 'all'>('all')
  const data = report.calibration?.[basis]
  const timeframes = data ? TIMEFRAME_ORDER.filter((tf) => data.by_timeframe[tf]) : []
  const chosen = timeframe !== 'all' && timeframes.includes(timeframe) ? timeframe : 'all'
  const bins = data ? (chosen === 'all' ? data.bins : (data.by_timeframe[chosen] ?? [])) : []
  const left = data ? Object.entries(data.excluded).filter(([, n]) => n > 0) : []

  return (
    <section aria-labelledby="outcome-heading" className="flex flex-col gap-2">
      <h2 id="outcome-heading" className="flex items-center gap-2 text-base font-medium">
        {label('fit')}
        <Hint term="fit" bare />
      </h2>
      {!report.calibration ? (
        <p className="text-sm text-muted-foreground">
          This report was made before this was recorded. A new backtest has it.
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <Toggle
              label="Counts or plans"
              value={basis}
              onChange={setBasis}
              options={[
                ['counts', 'Wave counts'],
                ['plans', 'Plans'],
              ]}
            />
            <Picker
              label={label('timeframe')}
              value={chosen}
              onChange={(v) => setTimeframe(v as Timeframe | 'all')}
              options={[
                { value: 'all', label: 'All lengths' },
                ...timeframes.map((tf) => ({ value: tf, label: candleName(tf) })),
              ]}
            />
          </div>
          <p className="text-sm">{TEXT[basis].about}</p>
          {!data || data.n === 0 ? (
            <p className="text-sm text-muted-foreground">
              Nothing was resolved in this run. A longer range gives more cases.
            </p>
          ) : (
            <>
              <ReliabilityChart
                title={`${basis === 'counts' ? 'Wave counts' : 'Plans'}: share of the ranking against outcome`}
                bins={bins}
                xLabel={TEXT[basis].xLabel}
              />
              <p className="text-xs text-muted-foreground">
                The dashed line is where both would be equal. The share of the ranking only compares
                the counts of one moment, so it is not expected to lie on it. Bars are 95%
                intervals. {basis === 'counts' ? 'Counts' : 'Plans'} overlap in time, so the true
                intervals are wider.
              </p>
            </>
          )}
          {data && left.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Left out{chosen === 'all' ? '' : ', all candle lengths'}:{' '}
              {left
                .map(
                  ([reason, n]) =>
                    `${countText(n, basis === 'counts' ? 'count' : 'plan')} ${exclusionText(reason)}`,
                )
                .join('; ')}
              .
            </p>
          )}
        </>
      )}
    </section>
  )
}
