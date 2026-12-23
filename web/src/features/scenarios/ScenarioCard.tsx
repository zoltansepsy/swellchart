import { Button } from '@/components/ui/button'
import { useCountActions } from '@/features/scenarios/actions'
import { CalibratedShort } from '@/features/scenarios/Calibrated'
import { LikelihoodBar } from '@/features/scenarios/LikelihoodBar'
import {
  hasLevel,
  likelihoodText,
  NO_LEVEL,
  pctFrom,
  scenarioTitle,
} from '@/features/scenarios/format'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { StatusBadge } from '@/features/scenarios/StatusBadge'
import { WaveText } from '@/features/scenarios/WaveText'
import type { Scenario } from '@/lib/contract'
import { formatPct, formatPrice } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

interface ScenarioCardProps {
  scenario: Scenario
  /** Distances are measured from it; hidden while it is null. */
  lastClose: number | null
  decimals: number
  selected: boolean
}

/** One count on the Scenarios screen. The title opens it in the inspector (the whole card is the target). */
export function ScenarioCard({ scenario: s, lastClose, decimals, selected }: ScenarioCardProps) {
  const actions = useCountActions()
  const p = (n: number) => formatPrice(n, decimals)
  const dist = (n: number) =>
    lastClose === null ? '' : ` (${formatPct(pctFrom(n, lastClose), 1)})`
  const target = s.targets[0]
  const low = target ? Math.min(...target.zone) : 0
  const high = target ? Math.max(...target.zone) : 0
  // The distance is to the edge nearer the last close, as the chart's target readout measures it.
  const near = lastClose === null || lastClose < low ? low : lastClose > high ? high : lastClose
  return (
    <li
      aria-current={selected ? 'true' : undefined}
      className={cn(
        'relative flex flex-col gap-1.5 rounded-lg border bg-card p-3 text-card-foreground',
        selected && 'ring-2 ring-ring/60',
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <RankBadge rank={s.rank} />
        <button
          type="button"
          onClick={() => useUi.getState().select({ kind: 'scenario', id: s.scenario_id })}
          className="rounded-sm text-left font-medium outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-3 focus-visible:after:ring-ring/50"
        >
          {scenarioTitle(s)}
        </button>
        <span className="text-xs text-muted-foreground">{s.degree}</span>
        <StatusBadge status={s.status} />
        <span className="ml-auto flex items-center gap-2">
          <LikelihoodBar value={s.relative_confidence} rank={s.rank} className="w-16" />
          <span className="price text-sm">{likelihoodText(s.relative_confidence)}</span>
        </span>
      </div>
      {s.calibrated && (
        <p className="text-right text-xs text-muted-foreground">
          <CalibratedShort figure={s.calibrated} />
        </p>
      )}
      <p className="text-sm">
        <WaveText text={s.position} degree={s.degree} capital />
      </p>
      <p className="price text-xs text-muted-foreground">
        <span className="text-invalidation">
          {hasLevel(s.invalidation.price)
            ? `Inv ${p(s.invalidation.price)}${dist(s.invalidation.price)}`
            : `Inv: ${NO_LEVEL}`}
        </span>
        {target && (
          <span className="text-target">
            {' · '}T1 {p(low)}–{p(high)}
            {dist(near)}
          </span>
        )}
      </p>
      <div className="relative z-10 -ml-2 flex gap-1">
        {s.rank !== null && s.rank !== undefined && (
          <Button size="xs" variant="ghost" onClick={() => actions.showOnChart(s)}>
            Show on chart
          </Button>
        )}
        <Button size="xs" variant="ghost" onClick={() => actions.explain(s)}>
          Explain
        </Button>
      </div>
    </li>
  )
}
