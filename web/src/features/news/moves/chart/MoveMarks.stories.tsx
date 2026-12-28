import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { PhoneSlots } from '@/features/chart/bar/rows'
import { ChartView } from '@/features/chart/ChartView'
import { denseStory } from '@/features/chart/DenseChart.stories'
import { MovesLayer } from '@/features/news/moves/chart/MovesLayer'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import type { PriceMove } from '@/lib/moves'
import { useUi } from '@/stores/ui'
import { candlesState, fixtureBars } from '@/test/candles'
import { ChartStory } from '@/test/ChartHarness'
import { instruments, resetStores } from '@/test/fixtures'
import { chartMoves, seedChartMoves, weekOfMoves } from '@/test/moveFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../../../.storybook/preview'

const BTC = instruments[0]!
// The bars end at the fixtures' clock.
const END = '2026-12-21T15:00:00Z'
const BARS = {
  // Ends an hour early, so that no time under the chart is cut at its left edge.
  '15m': fixtureBars({ count: 800, tf: '15m', end: '2026-12-21T14:00:00Z', volatility: 0.003 }),
  '1h': fixtureBars({ count: 400, tf: '1h', end: END }),
}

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
  moves,
  timeframe = '1h',
  phone = false,
}: {
  moves: PriceMove[]
  timeframe?: keyof typeof BARS
  phone?: boolean
}) {
  const chart = (slots?: PhoneSlots) => (
    <ChartStory
      instrument={BTC}
      timeframe={timeframe}
      candles={candlesState(BARS[timeframe], { key: `${BTC.key}|${timeframe}` })}
      fill={phone}
      overlays={
        <>
          <MovesLayer instrument={BTC.key} />
          {slots && (
            <PhoneRows slots={slots} instrument={BTC} scenarios={SCENARIOS_OFF} stream="live" />
          )}
        </>
      }
    />
  )
  return (
    <Providers seed={(c) => seedChartMoves(c, moves)}>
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

function setup(timeframe: keyof typeof BARS = '1h', layoutMode: 'phone' | 'desktop' = 'desktop') {
  return () => {
    resetStores()
    useUi.setState({ instrument: BTC.key, timeframe, layoutMode })
  }
}

const meta = preview.meta({
  title: 'Chart/Move marks',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

/** The empty state: nothing at all on the chart. */
export const None = meta.story({ beforeEach: setup(), render: () => <Story moves={[]} /> })

export const One = meta.story({
  beforeEach: setup(),
  render: () => <Story moves={chartMoves.slice(0, 1)} />,
})

export const CloseTogether = meta.story({
  beforeEach: setup(),
  render: () => <Story moves={chartMoves} />,
})

export const Week = meta.story({
  beforeEach: setup(),
  render: () => <Story moves={weekOfMoves} />,
})

export const Quarter = meta.story({
  tags: ['desktop-only'],
  beforeEach: setup('15m'),
  render: () => <Story moves={weekOfMoves} timeframe="15m" />,
})

/** Beside a long and a short position and five counts, on the whole chart screen. */
export const BesidePositions = meta.story({
  tags: ['desktop-only'],
  ...denseStory({ tf: '1h', hedge: true, quiet: true }),
})

export const Phone = meta.story({
  tags: ['phone-only'],
  beforeEach: setup('1h', 'phone'),
  render: () => <Story moves={chartMoves} phone />,
})
