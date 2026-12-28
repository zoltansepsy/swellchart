/** Rows 7 and 8: the chosen count's levels, then the counts to choose from and "Details". */
import { ChevronUp } from 'lucide-react'
import { RadioGroup } from 'radix-ui'
import { Link } from 'react-router'
import { useStore } from 'zustand'

import { Button } from '@/components/ui/button'
import { invalidLevel, nextTarget, rankedName } from '@/features/chart/bar/levels'
import { useChart } from '@/features/chart/overlays/hooks'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { likelihoodText } from '@/features/scenarios/format'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import type { Scenario } from '@/lib/contract'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/** What the levels of row 7 are worked out from; the distances follow the price in there. */
export interface PhoneLevels {
  scenario: Scenario
  reached: ReadonlySet<number>
  /** The last closed candle stands past the invalid level. */
  passed: boolean
}

function Levels({ levels, onOpen }: { levels: PhoneLevels; onOpen: () => void }) {
  const { store, decimals } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const { scenario, reached, passed } = levels
  const cells = [
    invalidLevel(scenario, close, decimals, passed, true),
    nextTarget(scenario, reached, close, decimals, true),
    {
      name: rankedName(scenario.rank),
      value: likelihoodText(scenario.relative_confidence),
      note: '',
    },
  ]
  return (
    <button
      type="button"
      data-testid="phone-levels"
      onClick={onOpen}
      className="grid min-h-11 w-full grid-cols-3 max-[379px]:grid-cols-2 items-center gap-2 border-t px-3 text-left text-xs focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset"
    >
      {cells.map((level, i) => (
        // Under 380 px the rank's share stands on its chip and in Details only.
        <span key={i} className={cn('min-w-0', i === 2 && 'max-[379px]:hidden')}>
          <span className="block text-muted-foreground">{level.name}</span>
          <span className="price block text-sm">{level.value}</span>
          {level.note && <span className="block text-muted-foreground">{level.note}</span>}
        </span>
      ))}
    </button>
  )
}

function Chips({ scenarios }: { scenarios: ChartScenarios }) {
  const { top, extra, highlighted } = scenarios
  // A sixth count, chosen from the list, takes the place of the fifth.
  const chips: Scenario[] = extra ? [...top.slice(0, 4), extra] : top
  const choose = (id: string) => useUi.getState().choose({ kind: 'scenario', id })
  return (
    <RadioGroup.Root
      aria-label="Wave counts, ranked. A ranking, not a probability"
      value={highlighted?.scenario_id ?? ''}
      onValueChange={choose}
      orientation="horizontal"
      loop
      className="flex items-center gap-1"
    >
      {chips.map((s) => (
        <RadioGroup.Item
          key={s.scenario_id}
          value={s.scenario_id}
          aria-label={`Count ${s.rank ?? ''}, ${likelihoodText(s.relative_confidence)}`}
          // The chosen one, pressed again, opens its full details.
          onClick={() => {
            if (s.scenario_id === highlighted?.scenario_id)
              useUi.getState().select({ kind: 'scenario', id: s.scenario_id })
          }}
          className="flex min-h-10 min-w-10 flex-1 flex-col items-center justify-center rounded-md px-1.5 text-xs max-[379px]:px-[3px] focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none data-[state=checked]:bg-secondary"
        >
          <RankBadge rank={s.rank} />
          <span className="price">{likelihoodText(s.relative_confidence)}</span>
        </RadioGroup.Item>
      ))}
    </RadioGroup.Root>
  )
}

export function PhonePeek({
  scenarios,
  enabled,
  empty,
  instrument,
  levels,
  onShowCounts,
  onDetails,
  onCount,
}: {
  scenarios: ChartScenarios
  /** The wave counts layer. */
  enabled: boolean
  /** What stands in place of the chips without any count. */
  empty: string
  instrument: string
  levels: PhoneLevels | null
  onShowCounts: () => void
  onDetails: () => void
  onCount: () => void
}) {
  const { supported, bitcoinOnly, runsOn } = useWaveSupport(instrument)
  const details = (
    <Button variant="outline" className="h-10 shrink-0" aria-haspopup="dialog" onClick={onDetails}>
      Details
      <ChevronUp aria-hidden className="max-[379px]:hidden" />
    </Button>
  )
  const row = (text: React.ReactNode, action?: React.ReactNode) => (
    <div
      data-testid="phone-peek"
      className="flex min-h-11 items-center gap-2 border-t px-3 py-1 text-xs"
    >
      <p className="min-w-0 flex-1">{text}</p>
      {action}
      {details}
    </div>
  )
  const market = runsOn[0]
  const open = (text: string) =>
    market && (
      <Link
        to="/chart"
        className="inline-block py-3 underline underline-offset-4"
        onClick={() => useUi.getState().setInstrument(market.key)}
      >
        {text} {market.name}
      </Link>
    )
  if (bitcoinOnly)
    return row(
      <>
        Wave counts are for Bitcoin only{market && '. '}
        {open('Open')}
      </>,
    )
  if (supported === false && market) return row(open('Wave counts run on'))
  if (!enabled)
    return row(
      'Wave counts are switched off',
      <Button variant="outline" className="h-10" onClick={onShowCounts}>
        Show
      </Button>,
    )
  if (scenarios.status === 'error')
    return row(
      'Wave counts could not be loaded',
      <Button variant="outline" className="h-10" onClick={scenarios.retry}>
        Try again
      </Button>,
    )
  if (scenarios.status === 'pending') return row('Loading wave counts…')
  if (scenarios.top.length === 0) return row(empty)
  return (
    <>
      {levels && <Levels levels={levels} onOpen={onCount} />}
      <div
        data-testid="phone-peek"
        className="flex flex-wrap items-end justify-end gap-x-2 border-t px-3 py-1"
      >
        {/* A name for the chips' numbers. */}
        <dl className="min-w-[13.5rem] flex-1">
          <dt className="text-xs text-muted-foreground">Wave counts, share of the ranking</dt>
          <dd>
            <Chips scenarios={scenarios} />
          </dd>
        </dl>
        {details}
      </div>
    </>
  )
}
