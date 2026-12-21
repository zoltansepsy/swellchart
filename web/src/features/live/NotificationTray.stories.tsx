import preview from '../../../.storybook/preview'
import { events, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useLive } from '@/stores/live'
import { NotificationTray } from './NotificationTray'

const meta = preview.meta({
  title: 'Live/NotificationTray',
  component: NotificationTray,
  tags: ['autodocs'],
  beforeEach: resetStores,
  decorators: [
    (Story) => (
      <Providers>
        <div className="flex min-h-96 justify-end">
          <Story />
        </div>
      </Providers>
    ),
  ],
})

const seed = () => {
  resetStores()
  for (const row of events) useLive.getState().receive(row)
}

export const Empty = meta.story({})
export const Unread = meta.story({ beforeEach: seed })
export const Open = meta.story({
  args: { defaultOpen: true },
  beforeEach: () => {
    seed()
  },
})
