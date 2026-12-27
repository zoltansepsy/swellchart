import type { QueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'

import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import { useChart } from '@/features/chart/overlays/hooks'
import type { CandlesState } from '@/features/chart/useCandles'
import { gapKeys } from '@/features/gaps/api'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { pivotKeys } from '@/features/pivots/api'
import { createLiveTailStore } from '@/features/prices/liveTail'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { chartGapFixtures, fixturePivots, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const SPOT = instruments[0]!
const CME = instruments.find((i) => i.symbol === 'BTC' && i.venue === 'cme')!
const TF: Timeframe = '1d'
const daily = fixtureBars({ count: 300, tf: TF })

function state(history: readonly Bar[]): CandlesState {
  return {
    key: 'story',
    status: 'success',
    error: null,
    history,
    recent: [],
    hasOlder: true,
    loadingOlder: false,
    olderError: null,
    loadOlder: () => {},
    retry: () => {},
    refreshRecent: () => {},
  }
}

const fixtures = chartGapFixtures({ bars: daily, tf: TF, count: 8, fvgCount: 10 })

/** The queries ChartMarketOverlays makes, answered from the fixtures. */
function seedChart(client: QueryClient) {
  seedGapQueries(client)
  client.setQueryData(
    gapKeys.list({
      instrument: ['BTC@cme-continuous'],
      kind: ['cme_session', 'maintenance'],
      tier: ['primary'],
      hidden: 'visible',
      limit: 2000,
    }),
    gapPage(fixtures.cme),
  )
  client.setQueryData(
    gapKeys.list({
      instrument: [SPOT.key],
      kind: ['fvg'],
      tf: [TF],
      status: ['open', 'partial'],
      limit: 2000,
    }),
    gapPage(fixtures.fvgs),
  )
  client.setQueryData(pivotKeys.level(SPOT.key, TF, 'medium'), fixturePivots(daily, TF, 0.035))
}

/** The real container, on the chart, with the fixtures in the query cache. */
function ChartStory({
  instrument = SPOT,
  children,
}: {
  instrument?: Instrument
  children?: ReactNode
}) {
  const panes = useUi((s) => s.panes)
  const [store] = useState(createLiveTailStore)
  return (
    <Providers seed={seedChart}>
      <div className="h-dvh">
        <ChartView
          instrument={instrument}
          timeframe={TF}
          candles={state(daily)}
          live={{ store, status: 'unavailable' }}
          panes={panes}
          feedStale={false}
          overlays={
            <>
              {children}
              <ChartMarketOverlays instrument={instrument} timeframe={TF} />
            </>
          }
        />
      </div>
    </Providers>
  )
}

function seed() {
  resetStores()
  useUi.setState({ instrument: SPOT.key, timeframe: TF, pivotSensitivity: 'medium' })
}

const meta = preview.meta({
  title: 'Chart/Gaps',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
  beforeEach: seed,
})

/** BTCUSDT spot: the BTC CME gaps at the basis-adjusted level (≈), FVGs and pivots. */
export const Default = meta.story({
  render: () => <ChartStory />,
})

/** The CME chart itself: exact levels, no FVGs. */
export const CmeChart = meta.story({
  beforeEach: () => {
    seed()
    useUi.setState({ instrument: CME.key, pivotSensitivity: 'off' })
  },
  render: () => <ChartStory instrument={CME} />,
})

// An old open gap, some 240 bars back: outside the view when the chart opens.
const OLD_GAP = fixtures.cme[6]!

/**
 * Selects a gap once the chart has laid out (ready, fonts, two frames), so the reveal scrolls at the
 * real pane width, and marks the story when it has drawn: the screenshot waits for the mark.
 */
function SelectAfterLayout({ id }: { id: string }) {
  const { store } = useChart()
  const [done, setDone] = useState(false)
  useEffect(() => {
    let cancelled = false
    let unsubscribe = () => {}
    const frames = (n: number) =>
      new Promise<void>((resolve) => {
        const step = (left: number) =>
          left === 0 ? resolve() : requestAnimationFrame(() => step(left - 1))
        step(n)
      })
    const go = async () => {
      await document.fonts.ready
      await frames(2)
      if (cancelled) return
      useUi.setState({ selection: { kind: 'gap', id } })
      await frames(3)
      if (!cancelled) setDone(true)
    }
    if (store.getState().ready) void go()
    else {
      unsubscribe = store.subscribe((state) => {
        if (!state.ready) return
        unsubscribe()
        void go()
      })
    }
    return () => {
      cancelled = true
      unsubscribe()
    }
  }, [store, id])
  return done ? <span data-gap-selected="true" hidden /> : null
}

/** An old open gap outside the view is selected: the chart scrolls to it and fits it. */
export const SelectedGap = meta.story({
  beforeEach: () => {
    seed()
    useUi.setState({ pivotSensitivity: 'off' })
  },
  render: () => (
    <ChartStory>
      <SelectAfterLayout id={String(OLD_GAP.id)} />
    </ChartStory>
  ),
})

/** Bar spacing 1.5: FVGs and their labels are hidden. */
export const ZoomedOut = meta.story({
  render: () => (
    <ChartStory>
      <ZoomOut />
    </ChartStory>
  ),
})

function ZoomOut() {
  const { chart, store, controller } = useChart()
  useEffect(() => {
    // Only once the labels hold their room on the right: a zoom in the same frame as that makes
    // the library count the room in the old bar width, and the picture differs from run to run.
    let frame = 0
    const zoom = () => {
      const held = controller.labels.restingOffset() !== null
      frame = requestAnimationFrame(
        held ? () => chart.timeScale().applyOptions({ barSpacing: 1.5 }) : zoom,
      )
    }
    if (store.getState().ready) zoom()
    const stop = store.subscribe((state, prev) => {
      if (state.ready && !prev.ready) zoom()
    })
    return () => {
      cancelAnimationFrame(frame)
      stop()
    }
  }, [chart, store, controller])
  return null
}

export const OverlaysOff = meta.story({
  beforeEach: () => {
    seed()
    useUi.setState({ showGaps: false, showFvgs: false, pivotSensitivity: 'off' })
  },
  render: () => <ChartStory />,
})
