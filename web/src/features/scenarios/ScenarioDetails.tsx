import { Waves } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { CardSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useCountActions } from '@/features/scenarios/actions'
import { useInstruments } from '@/features/instruments/instruments'
import { useIsCurrent, useScenario } from '@/features/scenarios/api'
import {
  DIRECTION_ARROW,
  hasLevel,
  levelText,
  likelihoodText,
  pctFrom,
  scenarioTitle,
  triggerWord,
} from '@/features/scenarios/format'
import { useLastClose } from '@/features/scenarios/lastClose'
import { CalibratedText } from '@/features/scenarios/Calibrated'
import { LikelihoodBar } from '@/features/scenarios/LikelihoodBar'
import { formatBasis } from '@/features/scenarios/notation'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { ScenarioHistory } from '@/features/scenarios/ScenarioHistory'
import { ScenarioTreeSection } from '@/features/scenarios/ScenarioTree'
import { ScoreBreakdown } from '@/features/scenarios/ScoreBreakdown'
import { StatusBadge } from '@/features/scenarios/StatusBadge'
import { NO_WINDOW, WINDOW_NOTE, windowText } from '@/features/scenarios/timeWindow'
import { WaveText } from '@/features/scenarios/WaveText'
import { ApiError } from '@/lib/api'
import { decimalsForTick, formatClock, formatPct, formatPrice } from '@/lib/format'
import { useUi } from '@/stores/ui'

const FINAL: ReadonlySet<string> = new Set(['invalidated', 'superseded'])

/** One wave count in full: pattern, position, invalidation and its rule, targets, score, history. */
export function ScenarioDetails({ id }: { id: string }) {
  const query = useScenario(id)
  const instruments = useInstruments()
  const data = query.data
  const scenario = data?.scenario
  const lastClose = useLastClose(scenario?.instrument ?? null, scenario?.timeframe ?? '1d')
  const actions = useCountActions()
  const current = useIsCurrent(data)

  if (!data || !scenario) {
    if (query.isError) {
      if (query.error instanceof ApiError && query.error.status === 404) {
        return (
          <EmptyState
            compact
            icon={Waves}
            title="This count was not found"
            action={
              <Button variant="outline" size="sm" onClick={() => useUi.getState().clearSelection()}>
                Clear selection
              </Button>
            }
          >
            No wave count has this id. It may be from an older analysis.
          </EmptyState>
        )
      }
      return (
        <ErrorState
          compact
          error={query.error}
          retrying={query.isFetching}
          onRetry={() => void query.refetch()}
        />
      )
    }
    return <CardSkeleton label="scenario" />
  }

  const s = scenario
  const tick = instruments.data?.find((i) => i.key === s.instrument)?.tick_size
  const decimals = tick === undefined ? 2 : decimalsForTick(tick)
  const p = (n: number) => formatPrice(n, decimals)
  const dist = (price: number) => (lastClose === null ? null : formatPct(pctFrom(price, lastClose)))
  const invDist = hasLevel(s.invalidation.price) ? dist(s.invalidation.price) : null

  return (
    <div className="flex flex-col gap-4 p-1">
      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          {current && <RankBadge rank={s.rank} />}
          <h3 className="text-base font-medium">{scenarioTitle(s)}</h3>
          <span aria-hidden className="text-muted-foreground">
            {DIRECTION_ARROW[s.direction]}
          </span>
          <StatusBadge status={s.status} />
        </div>
        {!current && (
          <p className="text-sm text-muted-foreground">
            <span className="font-medium text-foreground">Not among the current counts.</span>{' '}
            {FINAL.has(s.status ?? 'active')
              ? 'It has ended, so it is no longer ranked.'
              : `Newer pivots rank other ${s.timeframe} counts higher, so it left the top 20. The figures below are from when it last changed.`}
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          {s.degree} degree · {s.timeframe} · as of {formatClock(s.as_of)}
        </p>
      </header>

      <section aria-labelledby="scenario-position" className="flex flex-col gap-1">
        <h4 id="scenario-position" className="text-sm font-medium">
          Position
        </h4>
        <p className="text-sm">
          <WaveText text={s.position} degree={s.degree} capital />
        </p>
      </section>

      <section aria-labelledby="scenario-likelihood" className="flex flex-col gap-1">
        <h4 id="scenario-likelihood" className="text-sm font-medium">
          Likelihood
        </h4>
        <div className="flex items-center gap-2">
          <LikelihoodBar value={s.relative_confidence} rank={s.rank} meter className="w-24" />
          <span className="price text-sm">{likelihoodText(s.relative_confidence)}</span>
          <span className="price text-xs text-muted-foreground">Score {s.score.toFixed(2)}</span>
        </div>
        <p className="text-xs text-muted-foreground">
          Relative likelihood among current counts, not a probability.
        </p>
        {s.calibrated && (
          <div className="mt-1 flex flex-col gap-0.5">
            <h5 className="text-xs font-medium">Calibrated probability</h5>
            <p className="text-xs">
              <CalibratedText figure={s.calibrated} />
            </p>
          </div>
        )}
      </section>

      <section aria-labelledby="scenario-invalidation" className="flex flex-col gap-1">
        <h4 id="scenario-invalidation" className="text-sm font-medium">
          Invalidation
        </h4>
        <p className="text-sm">
          <span className="price text-invalidation">
            {levelText(s.invalidation.price, decimals)}
          </span>
          {invDist && (
            <span className="text-muted-foreground"> · {invDist} from the last close</span>
          )}
        </p>
        <p className="text-sm text-muted-foreground">
          <WaveText text={s.invalidation.rule} degree={s.degree} capital /> ·{' '}
          {triggerWord(s.invalidation.trigger)}
        </p>
      </section>

      <section aria-labelledby="scenario-targets" className="flex flex-col gap-2">
        <h4 id="scenario-targets" className="text-sm font-medium">
          Targets
        </h4>
        {s.targets.length === 0 && <p className="text-sm text-muted-foreground">No targets</p>}
        {s.targets.map((t, i) => {
          const low = Math.min(...t.zone)
          const high = Math.max(...t.zone)
          const a = dist(low)
          const b = dist(high)
          return (
            <div key={i} className="flex flex-col text-sm">
              <p>
                <span className="font-medium text-target">T{i + 1}</span>{' '}
                <span className="price">
                  {p(low)}–{p(high)}
                </span>
                {a && b && (
                  <span className="text-muted-foreground">
                    {' · '}
                    {a} to {b}
                  </span>
                )}
              </p>
              <p className="text-xs text-muted-foreground">
                {t.basis.map((x) => formatBasis(x, s.degree)).join(', ')}
                {t.basis.length > 0 && ' · '}
                strength {t.strength.toFixed(2)}
              </p>
              {s.time_windows && (
                <p className="text-xs text-muted-foreground">
                  {t.window ? windowText(t.window, s.degree, s.timeframe) : NO_WINDOW}
                </p>
              )}
            </div>
          )
        })}
        {s.targets.some((t) => t.window) && (
          <p className="text-xs text-muted-foreground">{WINDOW_NOTE}</p>
        )}
      </section>

      <ScoreBreakdown breakdown={s.score_breakdown} />

      <ScenarioTreeSection detail={data} current={current} />

      <ScenarioHistory detail={data} loading={query.isPlaceholderData} decimals={decimals} />

      <div className="flex flex-wrap gap-2">
        {current && s.rank != null && (
          <Button size="sm" variant="secondary" onClick={() => actions.showOnChart(s)}>
            Show on chart
          </Button>
        )}
        <Button size="sm" variant="outline" onClick={() => actions.explain(s)}>
          Explain
        </Button>
      </div>
    </div>
  )
}
