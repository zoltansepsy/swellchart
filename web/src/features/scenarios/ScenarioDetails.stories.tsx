import { countFigure } from '@/test/calibrationFixtures'
import type { QueryClient } from '@tanstack/react-query'

import { useFolds } from '@/components/foldStore'
import { scenarioKeys } from '@/features/scenarios/api'
import { ScenarioDetails } from '@/features/scenarios/ScenarioDetails'
import { ApiError } from '@/lib/api'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import {
  fixtureCorrection,
  fixtureDetail,
  fixtureScenarios,
  fixtureTerminal,
  seedLastClose,
  seedScenarioQueries,
} from '@/test/scenarioFixtures'
import { seedError, seedPending } from '@/test/seed'
import { mtfScenarios } from '@/test/mtfFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const BTC = instruments[0]!
const daily = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars: daily, tf: '1d' })
const count = scenarios[2]!
const id = count.scenario_id

function Details({ seed }: { seed: (client: QueryClient) => void }) {
  return (
    <Providers
      path="/scenarios"
      seed={(client) => {
        seedLastClose(client, { instrument: BTC.key, tf: '1d', bars: daily })
        seed(client)
      }}
    >
      {/* The inspector's width. */}
      <div className="h-dvh w-[22.5rem] overflow-y-auto border-r bg-card p-3">
        <ScenarioDetails id={id} />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Scenarios/Details',
  component: ScenarioDetails,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useFolds.setState({}, true)
    useUi.setState({ instrument: BTC.key, timeframe: '1d' })
  },
})

export const Default = meta.story({
  render: () => (
    <Details seed={(c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(count))} />
  ),
})

/** The current snapshot is known from the list; the history is still on its way. */
export const HistoryLoading = meta.story({
  render: () => (
    <Details
      seed={(c) => {
        seedScenarioQueries(c, { instrument: BTC.key, tf: '1d', scenarios })
        seedPending(c, scenarioKeys.detail(id))
      }}
    />
  ),
})

export const Invalidated = meta.story({
  render: () => (
    <Details
      seed={(c) => c.setQueryData(scenarioKeys.detail(id), fixtureTerminal(count, 'invalidated'))}
    />
  ),
})

/** A finished impulse: the correction after it, with its targets (#104). */
export const CorrectionInProgress = meta.story({
  render: () => (
    <Details seed={(c) => c.setQueryData(scenarioKeys.detail(id), fixtureCorrection(count))} />
  ),
})

export const NotFound = meta.story({
  render: () => (
    <Details
      seed={(c) => seedError(c, scenarioKeys.detail(id), new ApiError(404, 'Unknown scenario'))}
    />
  ),
})

export const Error = meta.story({
  render: () => (
    <Details
      seed={(c) => seedError(c, scenarioKeys.detail(id), new ApiError(500, 'Store unavailable'))}
    />
  ),
})

const tree = mtfScenarios()
const chain = ['scn-1w-1', 'scn-1d-1', 'scn-4h-1'].map((sid) =>
  Object.values(tree)
    .flat()
    .find((s) => s.scenario_id === sid)!,
)

/** A count in the middle of a tree: its parent above, its child below, the tree's score. */
export const WithTree = meta.story({
  beforeEach: () => useFolds.setState({ 'count-tree': true }),
  render: () => (
    <Providers
      path="/scenarios"
      seed={(c) =>
        c.setQueryData(scenarioKeys.detail(chain[1]!.scenario_id), {
          ...fixtureDetail(chain[1]!),
          tree: { ancestors: [chain[0]!], children: [chain[2]!], score: 0.62 },
        })
      }
    >
      <div className="h-dvh w-[22.5rem] overflow-y-auto border-r bg-card p-3">
        <ScenarioDetails id={chain[1]!.scenario_id} />
      </div>
    </Providers>
  ),
})

/** An invalidation at or below zero is no price: words stand where the level would. */
export const NoLevel = meta.story({
  render: () => (
    <Details
      seed={(c) =>
        c.setQueryData(
          scenarioKeys.detail(id),
          fixtureDetail({ ...count, invalidation: { ...count.invalidation, price: -26_820.57 } }),
        )
      }
    />
  ),
})

export const Calibrated = meta.story({
  render: () => (
    <Details
      seed={(c) =>
        c.setQueryData(
          scenarioKeys.detail(id),
          fixtureDetail({
            ...count,
            calibrated: countFigure({ pooled: true, timeframes: ['1d', '1w'] }),
          }),
        )
      }
    />
  ),
})

/** Price has passed the invalid level: the warning stands in words under the level. */
export const LevelPassed = meta.story({
  beforeEach: () => useFolds.setState({ 'count-changes': true }),
  render: () => (
    <Details
      seed={(c) => {
        const up = count.direction === 'up'
        const level = daily.at(-1)!.close * (up ? 1.02 : 0.98)
        c.setQueryData(
          scenarioKeys.detail(id),
          fixtureDetail({ ...count, invalidation: { ...count.invalidation, price: level } }),
        )
      }}
    />
  ),
})

/** With the counts of the candle length loaded, the share says its place among them. */
export const ListLoaded = meta.story({
  render: () => (
    <Details
      seed={(c) => {
        seedScenarioQueries(c, { instrument: BTC.key, tf: '1d', scenarios })
        c.setQueryData(scenarioKeys.detail(id), fixtureDetail(count))
      }}
    />
  ),
})

/** A target behind the last close says so. */
export const TargetPassed = meta.story({
  beforeEach: () => useFolds.setState({ 'count-targets': true }),
  render: () => (
    <Details
      seed={(c) => {
        const close = daily.at(-1)!.close
        const up = count.direction === 'up'
        // Behind the close in the direction of the wave in progress.
        const behind = (waves: number) => (waves % 2 === 1) === up
        const zone = (behind(count.waves.length) ? [0.98, 0.99] : [1.01, 1.02]).map(
          (f) => close * f,
        ) as [number, number]
        c.setQueryData(
          scenarioKeys.detail(id),
          fixtureDetail({
            ...count,
            targets: [{ ...count.targets[0]!, zone }, ...count.targets.slice(1)],
          }),
        )
      }}
    />
  ),
})
