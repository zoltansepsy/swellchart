import { ChartView } from '@/features/chart/ChartView'
import { ContextChip } from '@/features/context/chart/ContextChip'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { queryKeys } from '@/lib/queryKeys'
import { useUi } from '@/stores/ui'
import { candlesState, fixtureBars } from '@/test/candles'
import { ChartStory } from '@/test/ChartHarness'
import { instruments, resetStores } from '@/test/fixtures'
import { PhoneChartStory } from '@/test/PhoneChartStory'
import { markedMarketContext } from '@/test/marketContextFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases } from '@/test/releaseFixtures'
import preview from '../../../../.storybook/preview'

// The hourly bars end at the fixtures' clock, so the close release is just ahead of the last one.
const BARS = {
  '1h': fixtureBars({ count: 400, tf: '1h', end: '2026-12-21T15:00:00Z' }),
  '1d': fixtureBars({ count: 400, tf: '1d' }),
}

function Story({
  timeframe,
  marked,
  phone = false,
}: {
  timeframe: keyof typeof BARS
  marked?: boolean
  phone?: boolean
}) {
  const chart = { timeframe, candles: candlesState(BARS[timeframe]), overlays: <ReleaseLayer /> }
  return (
    <Providers
      seed={(c) => {
        c.setQueryData(queryKeys.releases, dueSoonReleases)
        if (marked) c.setQueryData(queryKeys.marketContext, markedMarketContext)
      }}
    >
      {phone ? (
        <PhoneChartStory {...chart} />
      ) : (
        <ChartStory
          {...chart}
          legendExtra={[{ owner: 'context', node: <ContextChip instrument={instruments[0]!} /> }]}
        />
      )}
    </Providers>
  )
}

function setup(timeframe: keyof typeof BARS, layoutMode: 'phone' | 'desktop' = 'desktop') {
  return () => {
    resetStores()
    useUi.setState({ timeframe, layoutMode })
  }
}

const meta = preview.meta({
  title: 'Chart/Releases',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

export const Hourly = meta.story({
  beforeEach: setup('1h'),
  render: () => <Story timeframe="1h" />,
})

export const Daily = meta.story({
  beforeEach: setup('1d'),
  render: () => <Story timeframe="1d" />,
})

export const Phone = meta.story({
  tags: ['phone-only'],
  beforeEach: setup('1h', 'phone'),
  render: () => <Story timeframe="1h" phone />,
})

/** The readings that are not normal, in the phone's warnings row. */
export const PhoneWithReadings = meta.story({
  tags: ['phone-only'],
  beforeEach: setup('1h', 'phone'),
  render: () => <Story timeframe="1h" marked phone />,
})
