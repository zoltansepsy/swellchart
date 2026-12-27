import { countFigure } from '@/test/calibrationFixtures'
import type { QueryClient } from '@tanstack/react-query'

import { scenarioKeys } from '@/features/scenarios/api'
import { ScenariosScreen } from '@/features/scenarios/ScenariosScreen'
import { ApiError } from '@/lib/api'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios, seedLastClose, seedScenarioQueries } from '@/test/scenarioFixtures'
import { seedError, seedPending } from '@/test/seed'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const BTC = instruments[0]!
const daily = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars: daily, tf: '1d' })
const key = scenarioKeys.current(BTC.key, '1d')

function Screen({
  seed,
  initialShowCandidates,
}: {
  seed: (client: QueryClient) => void
  initialShowCandidates?: boolean
}) {
  return (
    <Providers
      path="/scenarios"
      seed={(client) => {
        seedLastClose(client, { instrument: BTC.key, tf: '1d', bars: daily })
        seed(client)
      }}
    >
      <div className="h-dvh">
        <ScenariosScreen initialShowCandidates={initialShowCandidates} />
      </div>
    </Providers>
  )
}

const seeded = (client: QueryClient) =>
  seedScenarioQueries(client, { instrument: BTC.key, tf: '1d', scenarios })

const meta = preview.meta({
  title: 'Scenarios/Screen',
  component: ScenariosScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useUi.setState({ instrument: BTC.key, timeframe: '1d' })
  },
})

export const Default = meta.story({ render: () => <Screen seed={seeded} /> })

export const CandidatesClosed = meta.story({
  render: () => <Screen seed={seeded} initialShowCandidates={false} />,
})

export const Loading = meta.story({ render: () => <Screen seed={(c) => seedPending(c, key)} /> })

export const Empty = meta.story({
  render: () => (
    <Screen
      seed={(c) => seedScenarioQueries(c, { instrument: BTC.key, tf: '1d', scenarios: [] })}
    />
  ),
})

export const Error = meta.story({
  render: () => (
    <Screen
      seed={(c) => seedError(c, key, new ApiError(500, 'The wave count store did not answer'))}
    />
  ),
})

/** A calibration is in force: the figures stand beside the relative likelihoods. */
export const Calibrated = meta.story({
  render: () => (
    <Screen
      seed={(c) =>
        seedScenarioQueries(c, {
          instrument: BTC.key,
          tf: '1d',
          scenarios: scenarios.map((s) => ({ ...s, calibrated: countFigure() })),
        })
      }
    />
  ),
})
