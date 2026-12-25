import { ChartView } from '@/features/chart/ChartView'
import { RoadMapChip } from '@/features/roadmap/chart/RoadMapChip'
import { RoadMapLayer } from '@/features/roadmap/chart/RoadMapLayer'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import type { RoadMap } from '@/lib/roadMaps'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { roadMapBars, roadMaps, seedRoadMaps } from '@/test/roadMapFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const SPOT = instruments[0]!
const PERP = instruments[1]!
const BARS = { '4h': roadMapBars('4h'), '1d': roadMapBars('1d'), '1w': roadMapBars('1w', 250) }

interface StoryProps {
  map?: RoadMap
  instrument?: Instrument
  timeframe: keyof typeof BARS
}

/** The chart follows the store: "Whole map" can change the timeframe. Inside the providers, whose
 * router keeps the element it was first given. */
function Chart({ instrument = SPOT, timeframe }: StoryProps) {
  const shown = useUi((s) => s.timeframe)
  const tf = shown in BARS ? (shown as keyof typeof BARS) : timeframe
  return (
    <ChartStory
      key={tf}
      instrument={instrument}
      timeframe={tf}
      candles={candlesState(BARS[tf], { key: `${instrument.key}|${tf}` })}
      forming={false}
      overlays={<RoadMapLayer instrument={instrument} />}
      legendExtra={[{ owner: 'roadmap', node: <RoadMapChip instrument={instrument} /> }]}
    />
  )
}

function Story({ map = roadMaps.waiting, ...chart }: StoryProps) {
  return (
    <Providers seed={(c) => seedRoadMaps(c, [map])}>
      <Chart {...chart} />
    </Providers>
  )
}

function setup(timeframe: Timeframe, instrument = SPOT, logScale = false, whole = false) {
  return () => {
    resetStores()
    useUi.setState({ instrument: instrument.key, timeframe, logScale })
    if (whole) useUi.getState().fitRoadMap(roadMaps.waiting.id)
  }
}

const meta = preview.meta({
  title: 'Chart/Road map',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

export const Weekly = meta.story({
  beforeEach: setup('1w'),
  render: () => <Story timeframe="1w" />,
})

export const WeeklyLog = meta.story({
  beforeEach: setup('1w', SPOT, true),
  render: () => <Story timeframe="1w" />,
})

export const Daily = meta.story({
  beforeEach: setup('1d'),
  render: () => <Story timeframe="1d" />,
})

export const FourHours = meta.story({
  beforeEach: setup('4h'),
  render: () => <Story timeframe="4h" />,
})

export const Whole = meta.story({
  beforeEach: setup('1d', SPOT, false, true),
  render: () => <Story timeframe="1d" />,
})

export const WholeLog = meta.story({
  beforeEach: setup('1d', SPOT, true, true),
  render: () => <Story timeframe="1d" />,
})

export const SecondStage = meta.story({
  beforeEach: setup('1w', SPOT, true),
  render: () => <Story timeframe="1w" map={roadMaps.second} />,
})

/** Cancelled maps are drawn only when selected. */
export const Cancelled = meta.story({
  beforeEach: () => {
    setup('1d')()
    useUi.setState({ selection: { kind: 'roadmap', id: String(roadMaps.cancelled.id) } })
  },
  render: () => <Story timeframe="1d" map={roadMaps.cancelled} />,
})

export const OtherMarket = meta.story({
  beforeEach: setup('1d', PERP),
  render: () => <Story timeframe="1d" instrument={PERP} />,
})
