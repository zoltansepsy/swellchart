import type { QueryClient } from '@tanstack/react-query'

import { backtestKeys } from '@/features/backtests/api'
import { BacktestsScreen } from '@/features/backtests/BacktestsScreen'
import { ApiError } from '@/lib/api'
import {
  defaultRange,
  finishedRuns,
  fixtureEstimate,
  runList,
  seedBacktests,
  trimmedEstimate,
} from '@/test/backtestFixtures'
import { inForce, seedCalibration } from '@/test/calibrationFixtures'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedError, seedPending } from '@/test/seed'
import preview from '../../../.storybook/preview'

function Screen({
  seed,
  path = '/backtests',
}: {
  seed: (client: QueryClient) => void
  path?: string
}) {
  return (
    <Providers path={path} seed={seed}>
      <BacktestsScreen />
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Backtests/Runs',
  component: BacktestsScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Default = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedBacktests(c, { role: 'admin', runs: finishedRuns() })
        seedCalibration(c, { calibration: inForce() })
      }}
    />
  ),
})

export const Empty = meta.story({
  render: () => (
    <Screen seed={(c) => seedBacktests(c, { runs: [], estimate: fixtureEstimate() })} />
  ),
})

export const StartForm = meta.story({
  render: () => (
    <Screen
      path="/backtests?new=1"
      seed={(c) => {
        seedBacktests(c, { role: 'admin', runs: finishedRuns(), estimate: fixtureEstimate() })
        seedCalibration(c)
      }}
    />
  ),
})

export const Trimmed = meta.story({
  render: () => (
    <Screen seed={(c) => seedBacktests(c, { runs: [], estimate: trimmedEstimate() })} />
  ),
})

export const NoData = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedBacktests(c, { runs: [] })
        // The screenshots' clock, and the real one of a browsed Storybook.
        for (const range of [defaultRange(), defaultRange(Date.now())]) {
          seedError(
            c,
            backtestKeys.estimate(range),
            new ApiError(
              422,
              'There is no 1m price data for BTCUSDT@binance-spot and BTCUSDT@bybit-perp in this range.',
            ),
          )
        }
      }}
    />
  ),
})

export const ActiveRun = meta.story({
  render: () => <Screen seed={(c) => seedBacktests(c, { runs: runList() })} />,
})

export const Loading = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedBacktests(c)
        seedPending(c, backtestKeys.list)
      }}
    />
  ),
})

export const Error = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedBacktests(c)
        seedError(c, backtestKeys.list, new ApiError(500, 'The backtest store did not answer'))
      }}
    />
  ),
})
