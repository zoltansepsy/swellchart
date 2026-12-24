import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'
import { StaleDataBanner } from './StaleDataBanner'

const meta = preview.meta({
  title: 'Live/StaleDataBanner',
  component: StaleDataBanner,
  tags: ['autodocs'],
  args: { feeds: [], disconnected: false, timeZone: 'UTC' },
})

export const OneFeed = meta.story({
  args: { feeds: [{ name: 'BTC · CME continuous', lastBarClose: '2026-12-21T13:58:00Z' }] },
})
export const DelayedFeed = meta.story({
  name: 'Delayed feed',
  args: {
    feeds: [
      { name: 'BTC · CME continuous', lastBarClose: '2026-12-21T13:58:00Z', delay: 'about 8 h' },
    ],
  },
})
export const ManyFeeds = meta.story({
  args: {
    feeds: [
      { name: 'BTC · CME continuous', lastBarClose: '2026-12-21T13:58:00Z' },
      { name: 'ES · CME continuous', lastBarClose: '2026-12-21T13:58:00Z' },
      { name: 'GC · CME continuous', lastBarClose: null },
    ],
  },
})
export const Disconnected = meta.story({ args: { disconnected: true } })

export const BybitAccount = meta.story({
  name: 'Bybit account',
  args: { account: { readAt: '2026-12-21T09:50:00Z', sizing: true } },
  decorators: [
    (Story) => (
      <Providers>
        <Story />
      </Providers>
    ),
  ],
})
