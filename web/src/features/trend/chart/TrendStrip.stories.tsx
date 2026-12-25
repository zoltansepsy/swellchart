import { ChartView } from '@/features/chart/ChartView'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { TrendStripLayer } from '@/features/trend/chart/TrendStripLayer'
import { ChartTrendBadge } from '@/features/trend/TrendBadge'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { queryKeys } from '@/lib/queryKeys'
import { denseReleases } from '@/test/releaseFixtures'
import { seedTrend, seedTrendHistory } from '@/test/trendFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const BTC = instruments[0]!
const BARS = {
  '1d': fixtureBars({ count: 500, tf: '1d' }),
  '1w': fixtureBars({ count: 160, tf: '1w', volatility: 0.04 }),
}

function Story({ timeframe, releases }: { timeframe: keyof typeof BARS; releases?: boolean }) {
  return (
    <Providers
      seed={(c) => {
        seedTrend(c)
        seedTrendHistory(c)
        if (releases) c.setQueryData(queryKeys.releases, denseReleases)
      }}
    >
      <ChartStory
        instrument={BTC}
        timeframe={timeframe}
        candles={candlesState(BARS[timeframe], { key: `${BTC.key}|${timeframe}` })}
        forming={false}
        overlays={
          <>
            {releases && <ReleaseLayer />}
            <TrendStripLayer instrument={BTC} timeframe={timeframe} />
          </>
        }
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

/** Both layers on the price pane's bottom edge: the release names keep clear of the strip. */
export const DailyWithReleases = meta.story({
  beforeEach: setup('1d'),
  render: () => <Story timeframe="1d" releases />,
})
