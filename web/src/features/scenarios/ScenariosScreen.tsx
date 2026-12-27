import { Eye, Waves } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router'

import { TimeframePicker } from '@/app/shell/TimeframePicker'
import { useAlertLink } from '@/app/useAlertLink'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { Hint } from '@/components/Hint'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { instrumentName, useInstruments } from '@/features/instruments/instruments'
import { SHOWN_COUNTS, useScenario, useScenarios } from '@/features/scenarios/api'
import { useLastClose } from '@/features/scenarios/lastClose'
import { changedText } from '@/features/scenarios/plain'
import { ScenarioCard } from '@/features/scenarios/ScenarioCard'
import { WaveInstrumentsNote } from '@/features/scenarios/waveInstruments'
import { useWaveSupport } from '@/features/scenarios/waveSupport'
import { ApiError } from '@/lib/api'
import type { Scenario } from '@/lib/contract'
import { decimalsForTick } from '@/lib/format'
import { useUi } from '@/stores/ui'

/** `/scenarios?scenario=<id>` (alert links): that count's market and timeframe, and its details. */
function useScenarioLink() {
  const [params] = useSearchParams()
  const id = params.get('scenario')
  const query = useScenario(id || null)
  useAlertLink(
    'scenario',
    (found, instruments) => {
      const ui = useUi.getState()
      const count = query.data?.scenario
      if (count && instruments.some((i) => i.key === count.instrument)) {
        ui.setInstrument(count.instrument)
        ui.setTimeframe(count.timeframe)
      }
      // Also when it is gone: the details say so.
      ui.select({ kind: 'scenario', id: found })
    },
    !id || !query.isPending,
  )
}

/** The wave counts of one timeframe: the top five that the chart draws, then the candidates. */
export function ScenariosScreen({
  initialShowCandidates = true,
}: {
  initialShowCandidates?: boolean
}) {
  useScenarioLink()
  const key = useUi((s) => s.instrument)
  const timeframe = useUi((s) => s.timeframe)
  const selection = useUi((s) => s.selection)
  const instruments = useInstruments()
  const instrument = instruments.data?.find((i) => i.key === key)
  const query = useScenarios(instrument?.key ?? null, timeframe)
  const lastClose = useLastClose(instrument?.key ?? null, timeframe)
  const support = useWaveSupport(instrument?.key ?? null)
  const [showCandidates, setShowCandidates] = useState(initialShowCandidates)
  const decimals = instrument ? decimalsForTick(instrument.tick_size) : 2

  const all = query.data
  const none = support.bitcoinOnly && !all?.length
  const visible = all ? (showCandidates ? all : all.slice(0, SHOWN_COUNTS)) : []
  const visibleKey = visible.map((s) => s.scenario_id).join('|')
  // [ and ] walk the cards on screen and open each in the inspector.
  useEffect(() => {
    useUi.getState().setScenarioOrder(visibleKey === '' ? [] : visibleKey.split('|'), null)
    return () => useUi.getState().setScenarioOrder([], null)
  }, [visibleKey])

  const notYet = query.error instanceof ApiError && query.error.status === 501
  const selectedId = selection?.kind === 'scenario' ? selection.id : null
  const top = all?.slice(0, SHOWN_COUNTS) ?? []
  const candidates = all?.slice(SHOWN_COUNTS) ?? []

  const list = (items: Scenario[]) => (
    <ul className="flex flex-col gap-2">
      {items.map((s) => (
        <ScenarioCard
          key={s.scenario_id}
          scenario={s}
          lastClose={lastClose}
          decimals={decimals}
          selected={s.scenario_id === selectedId}
        />
      ))}
    </ul>
  )

  if (instruments.isError && !instruments.data) {
    return (
      <ErrorState
        error={instruments.error}
        onRetry={() => void instruments.refetch()}
        retrying={instruments.isFetching}
      />
    )
  }
  if (instruments.data?.length === 0) {
    return (
      <EmptyState icon={Eye} title="No instruments are watched">
        Add an instrument to the watchlist to see its wave counts.
      </EmptyState>
    )
  }

  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex max-w-3xl flex-col gap-4 p-4">
        <header className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
            <h1 className="text-xl font-semibold">Wave counts</h1>
            <Hint term="wave-count" bare />
            {instrument && (
              <span className="text-sm text-muted-foreground">{instrumentName(instrument)}</span>
            )}
            {all?.[0] && (
              <span className="text-xs whitespace-nowrap text-muted-foreground">
                {changedText(all[0].as_of)} <Hint term="last-changed" bare />
              </span>
            )}
          </div>
          {!none && (
            <>
              <TimeframePicker />
              <p className="text-xs text-muted-foreground">
                The shares are a ranking, not a probability: they compare the counts with each
                other.
                {all?.some((s) => s.calibrated) &&
                  ' A “measured” figure comes from past cases, with their number.'}
              </p>
            </>
          )}
        </header>

        {none ? (
          <EmptyState icon={Waves} title="No wave counts for this market">
            <WaveInstrumentsNote runsOn={support.runsOn} bitcoinOnly />
          </EmptyState>
        ) : notYet ? (
          <EmptyState icon={Waves} title="Wave counts are not available yet">
            The wave engine is not connected to this server yet.
          </EmptyState>
        ) : query.isError && !query.data ? (
          <ErrorState
            error={query.error}
            retrying={query.isFetching}
            onRetry={() => void query.refetch()}
          />
        ) : (
          <QueryStates
            query={query}
            label="wave counts"
            skeleton={<ListSkeleton rows={5} label="wave counts" />}
            empty={
              support.supported === false && support.runsOn.length > 0 ? (
                <EmptyState icon={Waves} title="No wave counts for this market">
                  <WaveInstrumentsNote runsOn={support.runsOn} />
                </EmptyState>
              ) : (
                <EmptyState icon={Waves} title={`No wave counts on ${timeframe} yet`}>
                  Counts appear after the next analysis run on this timeframe.
                </EmptyState>
              )
            }
          >
            {() => (
              <>
                <section aria-labelledby="shown-counts" className="flex flex-col gap-2">
                  <h2 id="shown-counts" className="text-sm font-medium">
                    Shown on the chart
                  </h2>
                  {list(top)}
                </section>
                {candidates.length > 0 && (
                  <>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="self-start"
                      aria-expanded={showCandidates}
                      aria-controls="candidate-counts"
                      onClick={() => setShowCandidates((v) => !v)}
                    >
                      {showCandidates
                        ? 'Hide the other counts'
                        : `Show ${candidates.length} more counts`}
                    </Button>
                    {showCandidates && (
                      <section
                        id="candidate-counts"
                        aria-labelledby="candidate-heading"
                        className="flex flex-col gap-2"
                      >
                        <h2 id="candidate-heading" className="text-sm font-medium">
                          More counts
                        </h2>
                        {list(candidates)}
                      </section>
                    )}
                  </>
                )}
              </>
            )}
          </QueryStates>
        )}
      </div>
    </div>
  )
}
