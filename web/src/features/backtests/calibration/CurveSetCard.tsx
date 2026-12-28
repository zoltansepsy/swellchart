import type { ReactNode } from 'react'

import { ReliabilityChart } from '@/features/backtests/report/ReliabilityChart'
import {
  BASIS_NAMES,
  brierText,
  leftOutText,
  testSentence,
  timeframesText,
} from '@/features/backtests/calibration/texts'
import { countText } from '@/lib/backtests'
import type { CalibrationBasis, Curve, CurveSet, Excluded } from '@/lib/calibration'

export function RescoredBadge() {
  return (
    <span className="rounded-md border px-1.5 py-0.5 text-xs font-medium text-warning">
      rescored
    </span>
  )
}

/** "Counts, used for 1 day and 1 week: 412 cases" */
export function CurveLine({ curve }: { curve: Curve }) {
  return (
    <p className="text-sm font-medium">
      {BASIS_NAMES[curve.basis]}, used for {timeframesText(curve.covers)}:{' '}
      <span className="price">{countText(curve.n, 'case')}</span>
    </p>
  )
}

function CurveBlockView({
  set,
  curve,
  excluded,
}: {
  set: CurveSet
  curve: Curve
  excluded: Excluded
}) {
  const test = set.tests.find(
    (t) => t.basis === curve.basis && t.covers.join() === curve.covers.join(),
  )
  const brier = test && brierText(test.brier, test.base_brier, test.difference, test.low, test.high)
  const left = leftOutText(excluded, curve.basis, curve.timeframes)
  return (
    <div className="flex flex-col gap-2 border-t pt-3">
      <CurveLine curve={curve} />
      {curve.pooled && (
        <p className="text-sm text-muted-foreground">
          Fitted on {timeframesText(curve.timeframes)} together and used for{' '}
          {timeframesText(curve.covers)}, which have fewer than 100 each.
        </p>
      )}
      {left && <p className="text-xs text-muted-foreground">{left}</p>}
      <ReliabilityChart
        title={`${BASIS_NAMES[curve.basis]}, ${timeframesText(curve.covers)}: curve and test years`}
        bins={test?.bins ?? []}
        blocks={curve.blocks}
        xLabel={
          curve.basis === 'counts'
            ? 'Share of the ranking when first shown'
            : 'Share of the ranking when made'
        }
      />
      {test && <p className="text-sm">{testSentence(test, curve)}</p>}
      {brier && <p className="text-xs text-muted-foreground">{brier}</p>}
    </div>
  )
}

/** The reason a button is off stands beside it. */
export function CurveSetCard({
  title,
  set,
  excluded,
  children,
  rescored,
}: {
  title: string
  set: CurveSet
  excluded: Excluded
  rescored?: boolean
  children?: ReactNode
}) {
  const missing = Object.entries(set.missing) as [CalibrationBasis, string][]
  return (
    <section aria-label={title} className="flex flex-col gap-3 rounded-lg border bg-card p-3">
      <h2 className="flex flex-wrap items-center gap-2 text-base font-medium">
        {title}
        {rescored && <RescoredBadge />}
      </h2>
      {rescored && (
        <p className="text-sm text-muted-foreground">
          Rescored, not replayed: the stored counts were scored again with the new weights. A new
          backtest with these weights is the real check.
        </p>
      )}
      {set.curves.map((curve) => (
        <CurveBlockView
          key={`${curve.basis}-${curve.covers.join()}`}
          set={set}
          curve={curve}
          excluded={excluded}
        />
      ))}
      {missing.map(([basis, reason]) => (
        <p key={basis} className="border-t pt-3 text-sm">
          <strong>{BASIS_NAMES[basis]}: no curve.</strong> {reason}
        </p>
      ))}
      {children}
    </section>
  )
}
