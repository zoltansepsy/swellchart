import preview from '../../../.storybook/preview'
import { accountKeys } from '@/features/account/queries'
import { ApiError } from '@/lib/api'
import { AccountHarness } from '@/test/AccountHarness'
import { connected, notConnected, type SeedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { seedError, seedPending } from '@/test/seed'
import { AccountScreen } from './AccountScreen'

const meta = preview.meta({
  title: 'Account/Screen',
  component: AccountScreen,
  tags: ['autodocs'],
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

/** The data is built on each render, so its ages are read against the story's clock. */
const show = (account?: () => SeedAccount) => () => <AccountHarness account={account} />

const HOUR = 3_600_000
const old = () => ({
  stale: true,
  last_sync_at: new Date(Date.now() - 3 * HOUR).toISOString(),
})

export const Connected = meta.story({ render: show() })
export const NotConnected = meta.story({ render: show(() => ({ account: notConnected })) })
export const Waiting = meta.story({
  render: show(() => ({
    account: connected({
      status: 'checking',
      key_saved_at: new Date(Date.now() - 20_000).toISOString(),
      checked_at: null,
      margin_mode: null,
      last_sync_at: null,
      stale: true,
      equity: null,
      fees: null,
    }),
  })),
})
export const Failing = meta.story({
  render: show(() => ({
    account: connected({
      status: 'failing',
      reason: 'unavailable',
      failing_since: new Date(Date.now() - 2 * HOUR).toISOString(),
      ...old(),
    }),
  })),
})
export const Blocked = meta.story({
  render: show(() => ({
    account: connected({ status: 'blocked', reason: 'ip_mismatch', ...old() }),
  })),
})
export const Stopped = meta.story({
  render: show(() => ({
    account: connected({
      status: 'stopped',
      reason: 'key_rejected',
      needs_new_key: true,
      ...old(),
    }),
  })),
})
export const CrossMargin = meta.story({
  render: show(() => ({ account: connected({ margin_mode: 'cross' }) })),
})
export const NoPositions = meta.story({
  render: show(() => ({
    positions: [],
    fills: { executions: [], next: null },
  })),
})
export const Loading = meta.story({
  render: () => <AccountHarness seed={(c) => seedPending(c, accountKeys.status)} />,
})
export const Error = meta.story({
  render: () => (
    <AccountHarness
      seed={(c) =>
        seedError(c, accountKeys.status, new ApiError(503, 'The database is not reachable.'))
      }
    />
  ),
})
