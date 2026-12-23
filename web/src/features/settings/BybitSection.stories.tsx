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
const show =
  (account: () => Account, role: Me['role'] = 'trader') =>
  () => (
    <SettingsHarness
      path="/settings/bybit"
      role={role}
      seed={(c) => seedAccount(c, { account: account() })}
    />
  )

export const NotConnected = meta.story({ render: show(() => notConnected) })
export const NotSetUp = meta.story({ render: show(() => notSetUp) })
export const NotSetUpAdmin = meta.story({ render: show(() => notSetUp, 'admin') })
export const NoAddress = meta.story({ render: show(() => noAddress) })
export const Checking = meta.story({ render: show(() => firstCheck()) })
export const Connected = meta.story({ render: show(() => connected()) })
export const Expiring = meta.story({
  render: show(() => connected({ key_expires_at: ahead(10 * DAY) })),
})
export const Failing = meta.story({
  render: show(() =>
    connected({
      status: 'failing',
      reason: 'unavailable',
      stale: true,
      failing_since: new Date(Date.now() - DAY / 24).toISOString(),
    }),
  ),
})
export const Blocked = meta.story({
  render: show(() =>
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
  ),
})
export const Stopped = meta.story({
  render: show(() =>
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
  ),
})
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
