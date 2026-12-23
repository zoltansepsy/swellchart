import preview from '../../../.storybook/preview'
import { resetStores, withDelay, withStale } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import { WatchList } from './WatchList'

const meta = preview.meta({
  title: 'Instruments/WatchList',
  component: WatchList,
  tags: ['autodocs'],
  beforeEach: () => {
    resetStores()
    useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
  },
  decorators: [
    (Story) => (
      <div className="w-60 rounded-lg border bg-card">
        <Story />
      </div>
    ),
  ],
})

export const Loaded = meta.story({
  render: () => (
    <Providers instruments={withStale(['BTC@cme-continuous'])}>
      <WatchList />
    </Providers>
  ),
})
export const DelayedMarket = meta.story({
  name: 'Delayed market',
  render: () => (
    <Providers instruments={withDelay(['BTC@cme-continuous'])}>
      <WatchList />
    </Providers>
  ),
})
export const Loading = meta.story({
  render: () => (
    <Providers instruments="loading">
      <WatchList />
    </Providers>
  ),
})
export const Error = meta.story({
  render: () => (
    <Providers instruments="error">
      <WatchList />
    </Providers>
  ),
})
export const Empty = meta.story({
  render: () => (
    <Providers instruments={[]}>
      <WatchList />
    </Providers>
  ),
})
