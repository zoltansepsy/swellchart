import preview from '../../../.storybook/preview'
import { accountKeys } from '@/features/account/queries'
import { ApiError } from '@/lib/api'
import type { Account } from '@/lib/account'
import type { Me } from '@/features/auth/me'
import {
  ahead,
  connected,
  firstCheck,
  noAddress,
  notConnected,
  notSetUp,
  seedAccount,
} from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { seedError, seedPending } from '@/test/seed'
import { SettingsHarness } from '@/test/SettingsHarness'
import { BybitSection } from './BybitSection'

const meta = preview.meta({
  title: 'Settings/Bybit',
  component: BybitSection,
  tags: ['autodocs'],
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

const DAY = 86_400_000

/** The account is built on each render, so its ages are read against the story's clock. */
const story = (account: () => Account, role: Me['role'] = 'trader') =>
  meta.story({
    render: () => (
      <SettingsHarness
        path="/settings/bybit"
        role={role}
        seed={(c) => seedAccount(c, { account: account() })}
      />
    ),
  })

export const NotConnected = story(() => notConnected)
export const NotSetUp = story(() => notSetUp)
export const NotSetUpAdmin = story(() => notSetUp, 'admin')
export const NoAddress = story(() => noAddress)
export const Checking = story(() => firstCheck())
export const Connected = story(() => connected())
export const Expiring = story(() => connected({ key_expires_at: ahead(10 * DAY) }))
export const Failing = story(() =>
  connected({
    status: 'failing',
    reason: 'unavailable',
    stale: true,
    failing_since: new Date(Date.now() - DAY / 24).toISOString(),
  }),
)
export const Blocked = story(() =>
  connected({
    status: 'blocked',
    reason: 'ip_mismatch',
    stale: true,
    checks: {
      read_only: true,
      personal_key: true,
      no_withdraw: true,
      ip_bound: true,
      unified: null,
    },
  }),
)
export const Stopped = story(() =>
  connected({
    status: 'stopped',
    reason: 'not_read_only',
    needs_new_key: true,
    stale: true,
    checks: {
      read_only: false,
      personal_key: true,
      no_withdraw: true,
      ip_bound: true,
      unified: true,
    },
  }),
)
export const Loading = meta.story({
  render: () => (
    <SettingsHarness path="/settings/bybit" seed={(c) => seedPending(c, accountKeys.status)} />
  ),
})
export const Error = meta.story({
  render: () => (
    <SettingsHarness
      path="/settings/bybit"
      seed={(c) =>
        seedError(c, accountKeys.status, new ApiError(503, 'The database is not reachable.'))
      }
    />
  ),
})
