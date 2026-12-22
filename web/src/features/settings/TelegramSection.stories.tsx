import preview from '../../../.storybook/preview'
import { telegramKeys } from '@/features/settings/telegramQueries'
import { ApiError } from '@/lib/api'
import { resetStores } from '@/test/fixtures'
import { seedError, seedPending } from '@/test/seed'
import { SettingsHarness } from '@/test/SettingsHarness'
import {
  recentAlerts,
  telegramBlocked,
  telegramLinked,
  telegramNotLinked,
} from '@/test/settingsFixtures'
import { LinkCodePanel } from './LinkCodePanel'
import { TelegramSection } from './TelegramSection'

const meta = preview.meta({
  title: 'Settings/Telegram',
  component: TelegramSection,
  tags: ['autodocs'],
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

const PATH = '/settings/telegram'
const withStatus = (status: unknown, role: 'admin' | 'trader' = 'trader') => (
  <SettingsHarness
    path={PATH}
    role={role}
    seed={(c) => {
      c.setQueryData(telegramKeys.status, status)
      c.setQueryData(telegramKeys.recent, { alerts: recentAlerts })
    }}
  />
)

export const NotLinked = meta.story({ render: () => withStatus(telegramNotLinked) })

export const LinkCode = meta.story({
  render: () => (
    <div className="mx-auto flex max-w-xl flex-col gap-3 bg-background p-4 text-foreground">
      <LinkCodePanel
        deepLink="https://t.me/SwellchartBot?start=Qm9sbGluZ2VyIQ12"
        command="/start Qm9sbGluZ2VyIQ12"
        expiresAt={Date.now() + 15 * 60_000}
        botUsername="SwellchartBot"
      />
    </div>
  ),
})

export const Linked = meta.story({ render: () => withStatus(telegramLinked) })
export const Blocked = meta.story({ render: () => withStatus(telegramBlocked) })
export const NotSetUp = meta.story({
  render: () => withStatus({ bot_username: null, link: null }),
})
export const NotSetUpAdmin = meta.story({
  render: () => withStatus({ bot_username: null, link: null }, 'admin'),
})
export const Loading = meta.story({
  render: () => <SettingsHarness path={PATH} seed={(c) => seedPending(c, telegramKeys.status)} />,
})
export const Error = meta.story({
  render: () => (
    <SettingsHarness
      path={PATH}
      seed={(c) =>
        seedError(c, telegramKeys.status, new ApiError(503, 'The database is not reachable.'))
      }
    />
  ),
})
