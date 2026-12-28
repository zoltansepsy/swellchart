import type { ComponentProps } from 'react'

import preview from '../../../.storybook/preview'
import { queryKeys } from '@/lib/queryKeys'
import { events, resetStores } from '@/test/fixtures'
import { closedMatch, match, seedMatches } from '@/test/matchFixtures'
import { Providers } from '@/test/Providers'
import { useLive } from '@/stores/live'
import { NotificationTray } from './NotificationTray'

const meta = preview.meta({
  title: 'Live/NotificationTray',
  component: NotificationTray,
  tags: ['autodocs'],
  beforeEach: resetStores,
  decorators: [
    (Story, { parameters }) => (
      <Providers seed={parameters.seed as ProvidersSeed}>
        <div className="flex min-h-96 justify-end">
          <Story />
        </div>
      </Providers>
    ),
  ],
})

type ProvidersSeed = ComponentProps<typeof Providers>['seed']

const seed = () => {
  resetStores()
  for (const row of events) useLive.getState().receive(row)
}

export const Empty = meta.story({})
/** Opened and empty, for a member who follows no market. */
export const FollowsNone = meta.story({
  args: { defaultOpen: true },
  parameters: {
    seed: ((c) => c.setQueryData(queryKeys.watchlist, { instruments: [] })) satisfies ProvidersSeed,
  },
})
export const Unread = meta.story({ beforeEach: seed })
export const Open = meta.story({
  args: { defaultOpen: true },
  beforeEach: () => {
    seed()
  },
})

export const ToConfirm = meta.story({
  args: { defaultOpen: true },
  beforeEach: seed,
  parameters: {
    seed: ((c) =>
      seedMatches(c, [
        match(),
        closedMatch(),
        match({ plan_id: 104, side: 'short' }),
        match({ plan_id: 105 }),
      ])) satisfies ProvidersSeed,
  },
})

/** More than a phone's screen holds: the trades and the events scroll together. */
export const ToConfirmLong = meta.story({
  args: { defaultOpen: true },
  beforeEach: () => {
    seed()
    for (let i = 0; i < 17; i++) {
      useLive.getState().receive({ ...events[i % events.length]!, id: 100 + i })
    }
  },
  parameters: ToConfirm.input.parameters,
})
