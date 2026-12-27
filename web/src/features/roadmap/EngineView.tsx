import { ErrorState } from '@/components/ErrorState'
import { ListSkeleton } from '@/components/Skeletons'
import { instrumentName, isBitcoin, useInstruments } from '@/features/instruments/instruments'
import { useAgreement } from '@/features/roadmap/engineApi'
import { timeframeText, verdictText } from '@/features/roadmap/engineText'
import { ZoneMeasure } from '@/features/roadmap/ZoneMeasure'
import { CalibratedShort } from '@/features/scenarios/Calibrated'
import { likelihoodText, patternName } from '@/features/scenarios/format'
import { formatClock } from '@/lib/format'
import type { ActiveStage, Agreement, EngineCount, RoadMap, TimeframeView } from '@/lib/roadMaps'

function Count({ count, leading }: { count: EngineCount; leading?: boolean }) {
  return (
    <li className="text-sm">
      <span className="price">
        {leading ? 'Leading count, #' : '#'}
        {count.rank} {patternName(count.pattern)} {count.direction} · {count.position} ·{' '}
        {likelihoodText(count.relative_confidence)}
        {count.calibrated && (
          <>
            {' · '}
            <CalibratedShort figure={count.calibrated} />
          </>
        )}
      </span>
      <span className="price block text-muted-foreground">{verdictText(count)}</span>
    </li>
  )
}

function Timeframe({ view }: { view: TimeframeView }) {
  return (
    <li className="flex flex-col gap-1">
      <p className="price text-sm">
        <span className="font-medium">{view.timeframe}</span> · {timeframeText(view)}
      </p>
      {view.stale && view.as_of && (
        <p className="text-sm text-muted-foreground">
          Analysis from {formatClock(view.as_of)}: may be out of date.
        </p>
      )}
      {(view.agreeing.length > 0 || view.leading) && (
        <ul className="flex flex-col gap-1.5 border-l pl-3">
          {view.agreeing.map((count) => (
            <Count key={count.scenario_id} count={count} />
          ))}
          {view.leading && <Count count={view.leading} leading />}
        </ul>
      )}
    </li>
  )
}

function Counts({ found }: { found: Agreement }) {
  const instruments = useInstruments().data ?? []
  const nameOf = (key: string) => {
    const instrument = instruments.find((i) => i.key === key)
    return instrument ? instrumentName(instrument) : key
  }
  if (found.counts_instrument === null) {
    return (
      <p className="text-sm text-muted-foreground">
        {isBitcoin(found.instrument)
          ? `${nameOf(found.instrument)} is not analysed, so there are no counts to compare.`
          : 'Wave counts are for Bitcoin only, so there are none to compare.'}
      </p>
    )
  }
  return (
    <>
      {found.counts_instrument !== found.instrument && (
        <p className="text-sm text-muted-foreground">
          Counts and targets are those of {nameOf(found.counts_instrument)}; prices can differ a
          little.
        </p>
      )}
      <ul className="flex flex-col gap-3">
        {found.timeframes.map((view) => (
          <Timeframe key={view.timeframe} view={view} />
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">
        A percentage ranks the counts of one timeframe. It is not the chance that the road map comes
        true, and not a trade signal.
      </p>
    </>
  )
}

/** Next to the active stage: the counts that agree with it, and what its zone holds. */
export function EngineView({ map, active }: { map: RoadMap; active: ActiveStage }) {
  const query = useAgreement(map, active)
  const stage = map.stages[active.number - 1]!
  // The worker can move the map on between the two requests: the list catches up.
  const found = query.data
  const behind = found !== undefined && found.stage?.number !== active.number
  return (
    <section aria-label="Engine" className="flex flex-col gap-2 border-t pt-3">
      <h3 className="text-sm font-semibold">What the engine’s counts say</h3>
      {found && !behind ? (
        <Counts found={found} />
      ) : query.isError && !behind ? (
        <ErrorState compact error={query.error} onRetry={() => void query.refetch()} />
      ) : (
        <ListSkeleton rows={3} label="counts" />
      )}
      <ZoneMeasure zone={{ instrument: map.instrument, low: stage.low, high: stage.high }} />
    </section>
  )
}
