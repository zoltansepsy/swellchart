import type { QueryClient } from '@tanstack/react-query'
import { Outlet } from 'react-router'

import { backtestKeys } from '@/features/backtests/api'
import { BacktestScreen } from '@/features/backtests/BacktestScreen'
import { ApiError } from '@/lib/api'
import {
  cancelledRun,
  failedRun,
  queuedRun,
  runningRun,
  seedBacktests,
} from '@/test/backtestFixtures'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedError } from '@/test/seed'
import preview from '../../../.storybook/preview'

function Run({ seed, id = 8 }: { seed: (client: QueryClient) => void; id?: number }) {
  return (
    <Providers
      path={`/backtests/${id}`}
      seed={seed}
      screens={[{ path: 'backtests/:id', element: <BacktestScreen /> }]}
    >
      <Outlet />
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Backtests/Run',
  component: BacktestScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Queued = meta.story({
  render: () => <Run seed={(c) => seedBacktests(c, { run: queuedRun() })} />,
})

export const WaitingForAnother = meta.story({
  render: () => (
    <Run
      seed={(c) =>
        seedBacktests(c, {
          run: queuedRun({
            detail: 'Another backtest is running. This one starts when it has finished.',
          }),
        })
      }
    />
  ),
})

export const Running = meta.story({
  render: () => <Run seed={(c) => seedBacktests(c, { run: runningRun() })} />,
})

export const Failed = meta.story({
  render: () => <Run seed={(c) => seedBacktests(c, { run: failedRun() })} />,
})

export const Cancelled = meta.story({
  render: () => <Run seed={(c) => seedBacktests(c, { run: cancelledRun() })} />,
})

export const NotFound = meta.story({
  render: () => (
    <Run
      id={99}
      seed={(c) => {
        seedBacktests(c)
        seedError(c, backtestKeys.run(99), new ApiError(404, 'No such backtest'))
      }}
    />
  ),
})
