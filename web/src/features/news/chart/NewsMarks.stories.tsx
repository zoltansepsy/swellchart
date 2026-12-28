import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { PhoneSlots } from '@/features/chart/bar/rows'
import { ChartView } from '@/features/chart/ChartView'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { NewsLayer } from '@/features/news/chart/NewsLayer'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { TrendStripLayer } from '@/features/trend/chart/TrendStripLayer'
import { queryKeys } from '@/lib/queryKeys'
import type { MarksTimeframe } from '@/lib/news'
import { useUi } from '@/stores/ui'
import { candlesState, fixtureBars } from '@/test/candles'
import { ChartStory } from '@/test/ChartHarness'
import { instruments, resetStores } from '@/test/fixtures'
import { mark, newsMarks, seedNewsMarks } from '@/test/newsFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases } from '@/test/releaseFixtures'
import { seedTrend, seedTrendHistory } from '@/test/trendFixtures'
import preview from '../../../../.storybook/preview'

const BTC = instruments[0]!
// The bars end at the fixtures' clock.
const END = '2026-12-21T15:00:00Z'
const BARS = {
  '15m': fixtureBars({ count: 400, tf: '15m', end: END, volatility: 0.003 }),
  '1h': fixtureBars({ count: 400, tf: '1h', end: END }),
  '1d': fixtureBars({ count: 400, tf: '1d', end: END }),
}
const OFFICIAL = newsMarks({
  official_only: true,
  since: '2026-11-21T15:00:00Z',
  marks: [
    mark(3, '2026-12-18T15:30:00Z', { source: 'sec', topic: 'regulation' }),
    mark(2, '2026-12-09T19:00:00Z', { source: 'fed', topic: 'macro' }),
    mark(1, '2026-11-25T13:30:00Z', { source: 'bea', topic: 'macro' }),
  ],
})

const SCENARIOS_OFF: ChartScenarios = {
  status: 'success',
  error: null,
  retry: () => {},
  all: [],
  top: [],
  shown: [],
  highlighted: null,
  extra: null,
  select: () => {},
}

function Story({
  timeframe,
  phone = false,
}: {
  timeframe: keyof typeof BARS & MarksTimeframe
  phone?: boolean
}) {
  const chart = (slots?: PhoneSlots) => (
    <ChartStory
      instrument={BTC}
      timeframe={timeframe}
      candles={candlesState(BARS[timeframe], { key: `${BTC.key}|${timeframe}` })}
      bare={phone}
      fill={phone}
      overlays={
        <>
          <ReleaseLayer />
          <TrendStripLayer instrument={BTC} timeframe={timeframe} />
          <NewsLayer />
          {slots && (
            <PhoneRows slots={slots} instrument={BTC} scenarios={SCENARIOS_OFF} stream="live" />
          )}
        </>
      }
    />
  )
  return (
    <Providers
      seed={(c) => {
        seedNewsMarks(c, timeframe, timeframe === '1d' ? OFFICIAL : newsMarks())
        c.setQueryData(queryKeys.releases, dueSoonReleases)
        seedTrend(c)
        seedTrendHistory(c)
      }}
    >
      {phone ? (
        <div className="h-dvh">
          <PhoneLayout instrument={BTC.key} chart={chart} />
        </div>
      ) : (
        chart()
      )}
    </Providers>
  )
}

function setup(timeframe: keyof typeof BARS, layoutMode: 'phone' | 'desktop' = 'desktop') {
  return () => {
    resetStores()
    useUi.setState({ instrument: BTC.key, timeframe, layoutMode })
  }
}

const meta = preview.meta({
  title: 'Chart/News marks',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

/** The release names and the news marks, one row above the other. */
export const FifteenMinutes = meta.story({
  beforeEach: setup('15m'),
  render: () => <Story timeframe="15m" />,
})

export const Hourly = meta.story({
  beforeEach: setup('1h'),
  render: () => <Story timeframe="1h" />,
})

/** Every layer of the price pane's bottom edge: the trend strip, release names, news marks. */
export const Daily = meta.story({
  beforeEach: setup('1d'),
  render: () => <Story timeframe="1d" />,
})

/** The phone's screen: its scale keeps the rows of the release names and the news marks free. */
export const Phone = meta.story({
  tags: ['phone-only'],
  beforeEach: setup('1h', 'phone'),
  render: () => <Story timeframe="1h" phone />,
})
