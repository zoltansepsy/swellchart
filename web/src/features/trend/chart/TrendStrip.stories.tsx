import { ChartView } from '@/features/chart/ChartView'
import { TrendStripLayer } from '@/features/trend/chart/TrendStripLayer'
import { ChartTrendBadge } from '@/features/trend/TrendBadge'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedTrend, seedTrendHistory } from '@/test/trendFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const BTC = instruments[0]!
const BARS = {
  '1d': fixtureBars({ count: 500, tf: '1d' }),
  '1w': fixtureBars({ count: 160, tf: '1w', volatility: 0.04 }),
}

function Story({ timeframe }: { timeframe: keyof typeof BARS }) {
  return (
    <Providers
      seed={(c) => {
        seedTrend(c)
        seedTrendHistory(c)
      }}
    >
      <ChartStory
        instrument={BTC}
        timeframe={timeframe}
        candles={candlesState(BARS[timeframe], { key: `${BTC.key}|${timeframe}` })}
        forming={false}
        overlays={<TrendStripLayer instrument={BTC} timeframe={timeframe} />}
        legendExtra={[{ owner: 'trend', node: <ChartTrendBadge instrument={BTC} /> }]}
      />
    </Providers>
  )
}

function setup(timeframe: keyof typeof BARS) {
  return () => {
    resetStores()
    useUi.setState({ instrument: BTC.key, timeframe })
  }
}

const meta = preview.meta({
  title: 'Chart/Trend filter',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

export const Daily = meta.story({
  beforeEach: setup('1d'),
  render: () => <Story timeframe="1d" />,
})

export const Weekly = meta.story({
  beforeEach: setup('1w'),
  render: () => <Story timeframe="1w" />,
})
