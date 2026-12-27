import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { useCountActions } from '@/features/scenarios/actions'
import { CalibratedShort } from '@/features/scenarios/Calibrated'
import { CountFacts } from '@/features/scenarios/CountFacts'
import { LikelihoodBar } from '@/features/scenarios/LikelihoodBar'
import { countTitle, likelihoodText } from '@/features/scenarios/format'
import { countPhrase } from '@/features/scenarios/plain'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { StatusBadge } from '@/features/scenarios/StatusBadge'
import { WaveText } from '@/features/scenarios/WaveText'
import type { LastClose } from '@/features/scenarios/plain'
import type { Scenario } from '@/lib/contract'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

interface ScenarioCardProps {
  scenario: Scenario
  /** Distances are measured from it; hidden while it is null. */
  lastClose: LastClose | null
  decimals: number
  selected: boolean
}

/** One count on the Wave counts screen. The title opens it in the details (the whole card is the target). */
export function ScenarioCard({ scenario: s, lastClose, decimals, selected }: ScenarioCardProps) {
  const actions = useCountActions()
  return (
    <li
      aria-current={selected ? 'true' : undefined}
      className={cn(
        'relative flex flex-col gap-2 rounded-lg border bg-card p-4 text-card-foreground',
        selected && 'ring-2 ring-ring/60',
      )}
    >
      <div className="flex flex-wrap items-center gap-2">
        <span className="flex items-center gap-1">
          <span aria-hidden>
            <RankBadge rank={s.rank} />
          </span>
          <button
            type="button"
            onClick={() => useUi.getState().select({ kind: 'scenario', id: s.scenario_id })}
            className="rounded-sm text-left text-base font-medium outline-none after:absolute after:inset-0 after:rounded-lg focus-visible:after:ring-3 focus-visible:after:ring-ring/50"
          >
            {countTitle(s)}
          </button>
        </span>
        <span className="text-xs text-muted-foreground">{s.degree} degree</span>
        <span className="flex items-center gap-1">
          <StatusBadge status={s.status} />
          <Hint term="count-status" bare className="[&_[data-hint]]:z-10" />
        </span>
        <span className="ml-auto flex items-center gap-2 text-sm">
          <LikelihoodBar value={s.relative_confidence} rank={s.rank} className="w-16" />
          <span>
            <span className="price">{likelihoodText(s.relative_confidence)}</span> of the ranking
          </span>
        </span>
      </div>
      {s.calibrated && (
        <p className="text-right text-xs text-muted-foreground">
          <CalibratedShort figure={s.calibrated} />
        </p>
      )}
      <div>
        <p className="text-base">{countPhrase(s)}</p>
        <p className="text-xs text-muted-foreground">
          <WaveText text={s.position} degree={s.degree} capital />
        </p>
      </div>
      <CountFacts
        scenario={s}
        lastClose={lastClose}
        decimals={decimals}
        pctDecimals={1}
        targets={s.targets.slice(0, 2)}
        edges="near"
      />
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
