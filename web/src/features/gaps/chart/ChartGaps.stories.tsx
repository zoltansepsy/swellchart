import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import { useChart } from '@/features/chart/overlays/hooks'
import type { CandlesState } from '@/features/chart/useCandles'
import { CME_LOOK, FVG_LOOK } from '@/features/gaps/chart/GapBandPrimitive'
import { GapBandsLayer } from '@/features/gaps/chart/GapBandsLayer'
import {
  cmeBands,
  fvgBands,
  fvgSummary,
  gapSummary,
  nearestOpen,
} from '@/features/gaps/chart/model'
import { pivotMarks, pivotSummary } from '@/features/pivots/chart/model'
import { PivotLayer } from '@/features/pivots/chart/PivotLayer'
import { createLiveTailStore } from '@/features/prices/liveTail'
import type { Timeframe } from '@/lib/contract'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { chartGapFixtures, fixturePivots } from '@/test/gapFixtures'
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
const byId = (gaps: Gap[]) => new Map(gaps.map((g) => [g.id, g]))
const cmeById = byId(fixtures.cme)
const fvgById = byId(fixtures.fvgs)

/** The view layers with props, as ChartMarketOverlays draws them from queries. */
function Layers({ approximate, pivots }: { approximate: boolean; pivots: boolean }) {
  const { decimals, store } = useChart()
  const showGaps = useUi((s) => s.showGaps)
  const showFvgs = useUi((s) => s.showFvgs)
  const bands = useMemo(
    () => cmeBands(fixtures.cme, { tf: TF, approximate, decimals }),
    [approximate, decimals],
  )
  const fvgs = useMemo(() => fvgBands(fixtures.fvgs, { tf: TF, decimals }), [decimals])
  const marks = useMemo(() => pivotMarks(fixturePivots(daily, TF, 0.035).levels[0]), [])
  const price = store.getState().latest?.bar.close ?? daily.at(-1)!.close
  return (
    <>
      {showFvgs && (
        <GapBandsLayer
          owner="fvgs"
          look={FVG_LOOK}
          bands={fvgs}
          gaps={fvgById}
          primary={false}
          summary={fvgSummary(fvgs, TF)}
        />
      )}
      {showGaps && (
        <GapBandsLayer
          owner="gaps"
          look={CME_LOOK}
          bands={bands}
          gaps={cmeById}
          primary
          summary={gapSummary(
            bands,
            nearestOpen(bands, price),
            price,
            decimals,
            'BTC@cme-continuous',
          )}
        />
      )}
      {pivots && (
        <PivotLayer
          marks={marks}
          summary={pivotSummary(fixturePivots(daily, TF, 0.035).levels[0], decimals)}
        />
      )}
    </>
  )
}

function ChartStory({
  instrument = SPOT,
  overlays,
}: {
  instrument?: Instrument
  overlays: ReactNode
}) {
  const panes = useUi((s) => s.panes)
  const [store] = useState(createLiveTailStore)
  return (
    <Providers>
      <div className="h-dvh">
        <ChartView
          instrument={instrument}
          timeframe={TF}
          candles={state(daily)}
          live={{ store, status: 'unavailable' }}
          panes={panes}
          feedStale={false}
          overlays={overlays}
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
  render: () => <ChartStory overlays={<Layers approximate pivots />} />,
})

/** The CME chart itself: exact levels. */
export const CmeChart = meta.story({
  render: () => (
    <ChartStory instrument={CME} overlays={<Layers approximate={false} pivots={false} />} />
  ),
})

/** An old open gap outside the view is selected: the chart scrolls to it and fits it. */
export const SelectedGap = meta.story({
  beforeEach: () => {
    seed()
    const open = fixtures.cme.find((g) => g.status !== 'filled') ?? fixtures.cme[0]!
    useUi.setState({ selection: { kind: 'gap', id: String(open.id) } })
  },
  render: () => <ChartStory overlays={<Layers approximate pivots={false} />} />,
})

/** Bar spacing 1.5: FVGs and their labels are hidden. */
export const ZoomedOut = meta.story({
  render: () => <ChartStory overlays={<ZoomOut />} />,
})

function ZoomOut() {
  const { chart, store } = useChart()
  useEffect(() => {
    const zoom = () => chart.timeScale().applyOptions({ barSpacing: 1.5 })
    if (store.getState().ready) zoom()
    return store.subscribe((state, prev) => {
      if (state.ready && !prev.ready) zoom()
    })
  }, [chart, store])
  return <Layers approximate pivots />
}

export const OverlaysOff = meta.story({
  beforeEach: () => {
    seed()
    useUi.setState({ showGaps: false, showFvgs: false, pivotSensitivity: 'off' })
  },
  render: () => <ChartStory overlays={<Layers approximate pivots={false} />} />,
})
