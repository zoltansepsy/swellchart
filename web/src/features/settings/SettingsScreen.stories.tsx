import preview from '../../../.storybook/preview'
import { settingsKeys } from '@/features/settings/queries'
import { telegramKeys } from '@/features/settings/telegramQueries'
import { ApiError } from '@/lib/api'
import { queryKeys } from '@/lib/queryKeys'
import { resetStores } from '@/test/fixtures'
import { seedError, seedPending } from '@/test/seed'
import { recentAlerts, telegramLinked } from '@/test/settingsFixtures'
import { SettingsHarness } from '@/test/SettingsHarness'
import { SettingsScreen } from './SettingsScreen'

const meta = preview.meta({
  title: 'Settings/Screen',
  component: SettingsScreen,
  tags: ['autodocs'],
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Overview = meta.story({ render: () => <SettingsHarness path="/settings" /> })
export const AdminOverview = meta.story({
  render: () => <SettingsHarness path="/settings" role="admin" />,
})
export const Account = meta.story({ render: () => <SettingsHarness path="/settings/account" /> })
export const Risk = meta.story({ render: () => <SettingsHarness path="/settings/risk" /> })
export const Filters = meta.story({ render: () => <SettingsHarness path="/settings/filters" /> })
export const Fees = meta.story({ render: () => <SettingsHarness path="/settings/fees" /> })
export const Alerts = meta.story({ render: () => <SettingsHarness path="/settings/alerts" /> })
export const Display = meta.story({ render: () => <SettingsHarness path="/settings/display" /> })
export const FollowedInstruments = meta.story({
  render: () => <SettingsHarness path="/settings/instruments" />,
})
export const FollowedNone = meta.story({
  render: () => (
    <SettingsHarness
      path="/settings/instruments"
      seed={(c) => c.setQueryData(queryKeys.watchlist, { instruments: [] })}
    />
  ),
})
export const Telegram = meta.story({
  render: () => (
    <SettingsHarness
      path="/settings/telegram"
      seed={(c) => {
        c.setQueryData(telegramKeys.status, telegramLinked)
        c.setQueryData(telegramKeys.recent, { alerts: recentAlerts })
      }}
    />
  ),
})
export const Analysis = meta.story({
  render: () => <SettingsHarness path="/settings/analysis" role="admin" />,
})
/** The Waves tab, which holds the "Nesting and confluence" group. */
export const AnalysisWaves = meta.story({
  render: () => <SettingsHarness path="/settings/analysis" role="admin" />,
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole('tab', { name: 'Waves' }, { timeout: 10000 }))
  },
})
export const WatchedInstruments = meta.story({
  render: () => <SettingsHarness path="/settings/watched" role="admin" />,
})
export const Members = meta.story({
  render: () => <SettingsHarness path="/settings/members" role="admin" />,
})
export const Loading = meta.story({
  render: () => (
    <SettingsHarness path="/settings/risk" seed={(c) => seedPending(c, settingsKeys.mine)} />
  ),
})
export const Error = meta.story({
  render: () => (
    <SettingsHarness
      path="/settings/risk"
      seed={(c) =>
        seedError(c, settingsKeys.mine, new ApiError(503, 'The database is not reachable.'))
      }
    />
  ),
})
