import preview from '../../../.storybook/preview'
import { instruments, resetStores, withDelay, withStale } from '@/test/fixtures'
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
const MORE = [
  ...instruments.filter((i) => ['BTCUSDT', 'BTC', 'ES'].includes(i.symbol)),
  ...(
    [
      ['ETH', 'cme', 'continuous'],
      ['ETHUSDT', 'binance', 'spot'],
      ['ETHUSDT', 'bybit', 'perp'],
    ] as const
  ).map(([symbol, venue, kind]) => ({
    ...instruments[0]!,
    key: `${symbol}@${venue}-${kind}`,
    symbol,
    venue,
    kind,
    delay_seconds: venue === 'cme' ? 28_800 : null,
  })),
]
export const MoreMarkets = meta.story({
  name: 'More markets',
  render: () => (
    <Providers instruments={MORE}>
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
