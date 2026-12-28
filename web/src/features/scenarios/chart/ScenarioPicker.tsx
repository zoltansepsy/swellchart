import { RadioGroup } from 'radix-ui'
import { useId } from 'react'

import { Hint } from '@/components/Hint'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { isBitcoin } from '@/features/instruments/instruments'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { likelihoodText, patternName } from '@/features/scenarios/format'
import { WaveInstrumentsNote } from '@/features/scenarios/waveInstruments'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import { ApiError } from '@/lib/api'
import type { Scenario } from '@/lib/contract'
import { useUi } from '@/stores/ui'

interface ScenarioPickerProps {
  state: ChartScenarios
  /** Said instead, when the counts' layer is off. */
  off?: boolean
  /** A replayed chart: it has no whole count to show. */
  replay?: boolean
  /** Said without counts, when nothing was analysed by the replay's time. */
  notAnalysed?: boolean
}

/** "Count 1, impulse up, wave 3 in progress, 41% relative likelihood": plain labels, no glyphs. */
function chipName(s: Scenario): string {
  const n = s.rank === null || s.rank === undefined ? 'Count' : `Count ${s.rank}`
  return `${n}, ${patternName(s.pattern).toLowerCase()} ${s.direction}, ${s.position}, ${likelihoodText(s.relative_confidence)} relative likelihood`
}

function Chip({ s, extra = false }: { s: Scenario; extra?: boolean }) {
  return (
    <RadioGroup.Item value={s.scenario_id} asChild>
      <Button
        size="sm"
        variant="outline"
        aria-label={chipName(s)}
        className="gap-1 px-1.5 data-[state=checked]:border-foreground data-[state=checked]:bg-secondary data-[state=checked]:text-secondary-foreground"
        onClick={() => useUi.getState().select({ kind: 'scenario', id: s.scenario_id })}
      >
        <RankBadge rank={s.rank} className={extra ? 'bg-muted text-muted-foreground' : undefined} />
        <span className="price">
          {s.rank ? `Count ${s.rank} ` : ''}
          {likelihoodText(s.relative_confidence)}
        </span>
      </Button>
    </RadioGroup.Item>
  )
}

/** Nothing stored: say why when the market is one the engine does not run on. */
function NoCounts({ timeframe }: { timeframe: string }) {
  const instrument = useUi((s) => s.instrument)
  const { supported, bitcoinOnly, runsOn } = useWaveSupport(instrument)
  return (
    <p className="text-xs text-muted-foreground">
      {bitcoinOnly || (supported === false && runsOn.length > 0) ? (
        <WaveInstrumentsNote runsOn={runsOn} bitcoinOnly={bitcoinOnly} />
      ) : (
        <>No wave counts on {timeframe} yet</>
      )}
    </p>
  )
}

/**
 * The counts' row above the chart: the top five and the chosen one outside them, one tab stop,
 * arrows move between counts and select. The figures are shares of a ranking, not probabilities.
 */
export function ScenarioPicker({
  state,
  off = false,
  replay = false,
  notAnalysed = false,
}: ScenarioPickerProps) {
  const captionId = useId()
  const timeframe = useUi((s) => s.timeframe)
  const instrument = useUi((s) => s.instrument)

  if (off) {
    return (
      <p className="flex items-center gap-2 text-xs text-muted-foreground">
        Wave counts are switched off
        <Button size="sm" variant="outline" onClick={() => useUi.getState().toggleScenarios()}>
          Show them
        </Button>
      </p>
    )
  }
  // Nothing to wait for on another coin's market.
  if (instrument !== null && !isBitcoin(instrument) && state.status !== 'success') {
    return <NoCounts timeframe={timeframe} />
  }
  if (state.status === 'pending') {
    return (
      <div className="flex gap-2" role="status">
        <span className="sr-only">Loading wave counts</span>
        {[0, 1, 2].map((i) => (
          <Skeleton key={i} className="h-8 w-24" />
        ))}
      </div>
    )
  }
  if (state.status === 'error') {
    const notYet = state.error instanceof ApiError && state.error.status === 501
    return (
      <p className="flex items-center gap-2 text-xs text-muted-foreground">
        {notYet ? 'Wave counts are not available yet' : 'Wave counts unavailable'}
        {!notYet && (
          <Button size="sm" variant="outline" onClick={state.retry}>
            Retry
          </Button>
        )}
      </p>
    )
  }
  if (state.top.length === 0) {
    return notAnalysed ? (
      <p className="text-xs text-muted-foreground">Not analysed at this time.</p>
    ) : (
      <NoCounts timeframe={timeframe} />
    )
  }

  const { highlighted, extra } = state
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1">
      <span className="flex items-center gap-1 text-xs text-muted-foreground">
        Wave counts, ranked
        <Hint term="ranking" bare />
      </span>
      <RadioGroup.Root
        aria-label="Wave counts"
        aria-describedby={captionId}
        value={highlighted?.scenario_id ?? ''}
        onValueChange={state.select}
        orientation="horizontal"
        loop
        className="flex min-w-0 flex-wrap items-center gap-1"
      >
        {state.top.map((s) => (
          <Chip key={s.scenario_id} s={s} />
        ))}
        {extra && (
          <>
            <span aria-hidden className="h-4 w-px bg-border" />
            <Chip s={extra} extra />
          </>
        )}
      </RadioGroup.Root>
      <p id={captionId} className="text-xs text-muted-foreground">
        A ranking, not a probability
      </p>
      {highlighted && !replay && (
        <span className="flex items-center gap-1">
          <Button
            size="sm"
            variant="ghost"
            onClick={() => useWholeCount.getState().show(highlighted)}
          >
            Whole count
          </Button>
          <Hint term="whole-count" bare />
        </span>
      )}
    </div>
  )
}
