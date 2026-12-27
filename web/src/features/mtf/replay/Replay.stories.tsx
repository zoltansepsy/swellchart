import { withTail } from '@/features/chart/candles'
import { MultiTimeframeGrid } from '@/features/mtf/MultiTimeframeGrid'
import { replayDomain } from '@/features/mtf/replay/domain'
import { ReplayBarView } from '@/features/mtf/replay/ReplayBar'
import { ReplaySingleChart } from '@/features/mtf/replay/ReplaySingleChart'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { instruments, resetStores } from '@/test/fixtures'
import { MTF_INSTRUMENT, mtfBars, seedMtf } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { FIXED_NOW_SECONDS } from '@/test/replayClock'
import { useUi } from '@/stores/ui'
import type { Timeframe } from '@/lib/contract'
import preview from '../../../../.storybook/preview'

const CME = instruments.find((i) => i.key === MTF_INSTRUMENT)!

/** A replay time `back` points before the end of the step timeframe's domain. */
function startReplay(stepTf: Timeframe, back: number) {
  const bars = mtfBars()[stepTf]
  const domain = replayDomain(withTail(bars, []), stepTf, FIXED_NOW_SECONDS)
  const time = domain[domain.length - back]!
  useReplay.getState().start(MTF_INSTRUMENT, FIXED_NOW_SECONDS)
  useReplay.getState().setTime(time)
  return time
}

const meta = preview.meta({
  title: 'Chart/Replay',
  component: ReplayBarView,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useReplay.getState().exit()
    useUi.setState({ instrument: MTF_INSTRUMENT, timeframe: '1d', layoutMode: 'desktop' })
  },
})

/** The grid four days before now: the counts are as they stood then, nothing after is drawn. */
export const GridReplay = meta.story({
  // The 2 × 2 grid is on the desktop layout only: there is no phone width to check.
  tags: ['desktop-only'],
  beforeEach: () => {
    useUi.setState({ chartLayout: 'grid' })
    // The grid steps on its main timeframe (1d): the time is one of that domain's closes.
    startReplay('1d', 4)
  },
  render: () => (
    <Providers
      path="/chart"
      seed={(client) => seedMtf(client, { replayAt: useReplay.getState().time })}
    >
      <div className="h-dvh">
        <MultiTimeframeGrid instrument={CME} />
      </div>
    </Providers>
  ),
})

/** One chart replayed on a tablet. */
export const SingleReplay = meta.story({
  beforeEach: () => {
    useUi.setState({ layoutMode: 'tablet', chartLayout: 'single', timeframe: '1h' })
    startReplay('1h', 60)
  },
  render: () => (
    <Providers
      path="/chart"
      seed={(client) => seedMtf(client, { timeframe: '1h', replayAt: useReplay.getState().time })}
    >
      <div className="h-dvh">
        <ReplaySingleChart instrument={CME} />
      </div>
    </Providers>
  ),
})

export const SingleReplayPhone = meta.story({
  beforeEach: () => {
    useUi.setState({ layoutMode: 'phone', chartLayout: 'single', timeframe: '1h' })
    startReplay('1h', 60)
  },
  render: () => (
    <Providers
      path="/chart"
      seed={(client) => seedMtf(client, { timeframe: '1h', replayAt: useReplay.getState().time })}
    >
      <div className="h-dvh">
        <ReplaySingleChart instrument={CME} />
      </div>
    </Providers>
  ),
})

const DOMAIN = Array.from({ length: 200 }, (_, i) => 1_766_000_000 + i * 3600)
const noop = () => {}

function Bars() {
  const props = {
    domain: DOMAIN,
    stepTf: '1h' as const,
    onTime: noop,
    onPlaying: noop,
    onSpeed: noop,
    onExit: noop,
  }
  return (
    <Providers>
      <div className="flex flex-col gap-4 bg-background p-4">
        <ReplayBarView {...props} time={DOMAIN[100]!} playing={false} speed={1} />
        <ReplayBarView {...props} time={DOMAIN[100]!} playing speed={4} />
        <ReplayBarView {...props} time={DOMAIN[0]!} playing={false} speed={1} />
        <ReplayBarView
          {...props}
          time={DOMAIN[199]!}
          playing={false}
          speed={8}
          note="The selected count is not stored at this time; showing the main timeframe's top tree."
        />
        <ReplayBarView {...props} domain={[]} time={null} playing={false} speed={1} />
      </div>
    </Providers>
  )
}

/** Mid-way, playing, at the first bar, at the last bar with a note, and still loading. */
export const ReplayBarStates = meta.story({ render: () => <Bars /> })
