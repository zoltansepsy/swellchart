import { Waves } from 'lucide-react'

import { Fold } from '@/components/Fold'
import { Hint } from '@/components/Hint'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { CardSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useCountActions } from '@/features/scenarios/actions'
import { useInstruments } from '@/features/instruments/instruments'
import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'
import { useIsCurrent, useScenario, useScenarios } from '@/features/scenarios/api'
import { label, targetLabel } from '@/features/help/terms'
import {
  countTitle,
  DIRECTION_ARROW,
  hasLevel,
  likelihoodText,
  NO_LEVEL,
  pctFrom,
} from '@/features/scenarios/format'
import { useLastClose } from '@/features/scenarios/lastClose'
import { CalibratedText } from '@/features/scenarios/Calibrated'
import { CountFacts } from '@/features/scenarios/CountFacts'
import { LikelihoodBar } from '@/features/scenarios/LikelihoodBar'
import {
  awayRangeText,
  basisWords,
  calibratedName,
  detailsLine,
  ended,
  invalidSide,
  pastSide,
  placeText,
  ruleWords,
  targetReached,
  areaText,
  type LastClose,
  changedText,
} from '@/features/scenarios/plain'
import { RankBadge } from '@/features/scenarios/RankBadge'
import { ScenarioHistory } from '@/features/scenarios/ScenarioHistory'
import { ScenarioTreeSection } from '@/features/scenarios/ScenarioTree'
import { describeScenarioEvent } from '@/features/scenarios/evolution'
import { ScoreBreakdown } from '@/features/scenarios/ScoreBreakdown'
import { StatusBadge } from '@/features/scenarios/StatusBadge'
import { WaveText } from '@/features/scenarios/WaveText'
import { ApiError } from '@/lib/api'
import type { Scenario } from '@/lib/contract'
import { decimalsForTick, formatClock, formatPrice } from '@/lib/format'
import { useUi } from '@/stores/ui'

/** One wave count in full: the sentence, its levels and place in the ranking, then the folds. */
export function ScenarioDetails({ id }: { id: string }) {
  const query = useScenario(id)
  const instruments = useInstruments()
  const data = query.data
  const scenario = data?.scenario
  // In a replay nothing of today is said: not the last close, the state, the rank or what followed.
  const replay = useReplay(replayActiveFor(scenario?.instrument ?? null))
  const latest = useLastClose(
    replay ? null : (scenario?.instrument ?? null),
    scenario?.timeframe ?? '1d',
  )
  const lastClose = replay ? null : latest
  const actions = useCountActions()
  const current = useIsCurrent(data)
  const list = useScenarios(scenario?.instrument ?? null, scenario?.timeframe ?? '1d')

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
    return <CardSkeleton label="wave count" />
  }

  const s = scenario
  const tick = instruments.data?.find((i) => i.key === s.instrument)?.tick_size
  const decimals = tick === undefined ? 2 : decimalsForTick(tick)
  const p = (n: number) => formatPrice(n, decimals)
  const line = detailsLine(s)
  const rank = current && !replay ? (s.rank ?? null) : null
  const total = list.data?.length
  const level = hasLevel(s.invalidation.price) ? p(s.invalidation.price) : null
  const byClose = s.invalidation.trigger === 'close_beyond'
  const over = !replay && ended(s)
  const end = over
    ? data.events.findLast((e) => e.type === 'invalidated' || e.type === 'superseded')
    : undefined

  return (
    <div className="flex flex-col gap-4 p-1">
      {end && (
        <p className="text-sm text-warning">
          <time dateTime={end.ts}>{formatClock(end.ts)}</time>:{' '}
          {describeScenarioEvent(end, s.degree, decimals, invalidSide(s))}
        </p>
      )}

      <header className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <span className="flex items-center gap-1">
            {current && !replay && (
              <span aria-hidden>
                <RankBadge rank={s.rank} />
              </span>
            )}
            <h3 className="text-base font-medium">{countTitle(s, rank)}</h3>
          </span>
          <span aria-hidden className="text-muted-foreground">
            {DIRECTION_ARROW[s.direction]}
          </span>
          {!replay && (
            <span className="flex items-center gap-1">
              <StatusBadge status={s.status} />
              <Hint term="count-status" bare />
            </span>
          )}
        </div>
        {replay && (
          <p className="text-sm text-muted-foreground">
            Replay: what happened to this count later is not shown.
          </p>
        )}
        {!current && !replay && (
          <p className="text-sm text-muted-foreground">
            <span className="font-medium text-foreground">Not among the current counts.</span>{' '}
            {over
              ? 'It has ended, so it is no longer ranked.'
              : `Newer swing points rank other ${s.timeframe} counts higher, so it left the top 20. The figures below are from when it last changed.`}
          </p>
        )}
        <p className="text-xs text-muted-foreground">
          {s.degree} degree · {s.timeframe}
          {!replay && (
            <>
              {' '}
              · {/* The hint never stands alone on a line. */}
              <span className="whitespace-nowrap">
                {changedText(s.as_of)} <Hint term="last-changed" bare />
              </span>
            </>
          )}
        </p>
      </header>

      <div className="flex flex-col gap-1">
        <p className="text-base">
          {line.lead}
          <strong className="font-semibold">{line.strong}</strong>
          {line.rest}
        </p>
        {!over && (
          <p className="text-xs text-muted-foreground">
            <WaveText text={s.position} degree={s.degree} capital />
          </p>
        )}
      </div>

      <CountFacts
        scenario={s}
        lastClose={lastClose}
        replay={replay}
        decimals={decimals}
        pctDecimals={2}
        targets={s.targets.slice(0, 1)}
        edges="both"
      />

      {!replay && (
        <section aria-labelledby="scenario-ranking" className="flex flex-col gap-1">
          <h4 id="scenario-ranking" className="text-xs text-muted-foreground">
            <Hint term="ranking">Place in the ranking</Hint>
          </h4>
          {over ? (
            <p className="text-sm">Not ranked any more</p>
          ) : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <LikelihoodBar value={s.relative_confidence} rank={s.rank} meter className="w-24" />
                <span className="text-sm text-muted-foreground">
                  <span className="price text-base text-foreground">
                    {likelihoodText(s.relative_confidence)}
                  </span>{' '}
                  of the ranking
                  {rank !== null &&
                    `, ${total === undefined ? `rank ${rank}` : placeText(rank, total)}`}
                </span>
              </div>
              <p className="text-xs text-muted-foreground">
                A ranking, not a probability: it compares the counts with each other. It is not the
                chance that this count comes true.
              </p>
            </>
          )}
          {s.calibrated && (
            <div className="mt-1 flex flex-col gap-0.5">
              <h5 className="text-xs font-medium">
                <Hint term="calibrated">{calibratedName(s.calibrated)}</Hint>
              </h5>
              <p className="text-xs">
                <CalibratedText figure={s.calibrated} />
              </p>
            </div>
          )}
        </section>
      )}

      {(replay || s.status !== 'superseded') && (
        <section aria-labelledby="scenario-invalidation" className="flex flex-col gap-1">
          <h4 id="scenario-invalidation" className="text-xs text-muted-foreground">
            {over ? 'What proved it wrong' : 'What would prove it wrong'}
          </h4>
          <p className="text-sm">
            {level === null
              ? `No price above zero: ${NO_LEVEL} can break it.`
              : over
                ? byClose
                  ? `A candle closed ${pastSide(s)} ${level}.`
                  : `Price traded ${pastSide(s)} ${level}.`
                : byClose
                  ? `A candle that closes ${pastSide(s)} ${level} and is not a spike.`
                  : `Any trade ${pastSide(s)} ${level} outside a spike candle.`}{' '}
            <WaveText
              text={ruleWords(s.invalidation.rule, invalidSide(s))}
              degree={s.degree}
              capital
            />
          </p>
        </section>
      )}

      <div>
        <Fold
          id="count-targets"
          title="All targets"
          term="target"
          summary={
            s.targets.length === 1 ? '1 price area' : `${s.targets.length || 'no'} price areas`
          }
        >
          <Targets scenario={s} lastClose={lastClose} decimals={decimals} />
        </Fold>
        <Fold
          id="count-score"
          title="Why this score"
          term="score"
          summary={`score ${s.score.toFixed(2)} of 1`}
        >
          <ScoreBreakdown score={s.score} breakdown={s.score_breakdown} />
        </Fold>
        {!replay && (
          <>
            <Fold
              id="count-waves"
              title="Each wave"
              pro="closed"
              summary={`${s.waves.length} ${s.waves.length === 1 ? 'wave' : 'waves'}`}
            >
              <ul aria-label="Waves" className="flex flex-col gap-1 text-sm">
                {s.waves.map((w, i) => (
                  <li key={i}>
                    <WaveText text={`wave ${w.label}`} degree={s.degree} capital />
                    {w.confirmed !== false
                      ? ' ended'
                      : over
                        ? ' not finished when the count ended'
                        : ' in progress'}
                    {w.confirmed !== false && w.end.price != null && ` at ${p(w.end.price)}`}
                    {w.confirmed !== false && w.end.ts && `, ${formatClock(w.end.ts)}`}
                  </li>
                ))}
              </ul>
            </Fold>
            <ScenarioTreeSection detail={data} current={current} />
            <ScenarioHistory detail={data} loading={query.isPlaceholderData} decimals={decimals} />
          </>
        )}
      </div>

      <div className="flex flex-wrap gap-2">
        {!replay && current && s.rank != null && (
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

/** Every target area with its distance, why it stands there and how much meets in it. */
function Targets({
  scenario: s,
  lastClose,
  decimals,
}: {
  scenario: Scenario
  lastClose: LastClose | null
  decimals: number
}) {
  const p = (n: number) => formatPrice(n, decimals)
  if (s.targets.length === 0) return <p className="text-sm text-muted-foreground">No targets</p>
  return (
    <ul className="flex flex-col gap-3">
      {s.targets.map((t, i) => {
        const low = Math.min(...t.zone)
        const high = Math.max(...t.zone)
        return (
          <li key={i} className="flex flex-col gap-0.5 text-sm">
            <p className="flex flex-wrap items-baseline gap-x-2">
              <span className="font-medium text-target">{targetLabel(i + 1)}</span>
              <span className="price whitespace-nowrap">{areaText(t.zone, p)}</span>
            </p>
            {lastClose !== null && (
              <p className="text-xs text-muted-foreground">
                {targetReached(s, t.zone, lastClose) && `${label('target-passed')}: `}
                {awayRangeText(pctFrom(low, lastClose.price), pctFrom(high, lastClose.price), 2)}
              </p>
            )}
            {t.basis.length > 0 && (
              <p className="text-xs text-muted-foreground">
                Why there:{' '}
                <span aria-hidden>{t.basis.map((b) => basisWords(b, s.degree)).join('; ')}</span>
                <span className="sr-only">
                  {t.basis.map((b) => basisWords(b, null)).join('; ')}
                </span>{' '}
                <Hint term="target-basis" bare />
              </p>
            )}
            <p className="text-xs text-muted-foreground">
              Strength of the area <span className="price">{t.strength.toFixed(2)}</span>{' '}
              <Hint term="target-strength" bare />
            </p>
          </li>
        )
      })}
    </ul>
  )
}
