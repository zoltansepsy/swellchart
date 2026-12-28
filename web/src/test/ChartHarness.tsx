import { useState, type ReactNode } from 'react'

import { ChartView, type LegendSlot } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import type { CandlesState } from '@/features/chart/useCandles'
import { createLiveTailStore } from '@/features/prices/liveTail'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { instruments } from '@/test/fixtures'
import { useUi } from '@/stores/ui'

const BTC = instruments[0]!

export interface ChartStoryProps {
  instrument?: Instrument
  timeframe?: Timeframe
  candles: CandlesState
  status?: LiveStatus
  /** Adds a forming bar to the live store, as the stream would. */
  forming?: boolean
  feedStale?: boolean
  overlays?: ReactNode
  legendExtra?: readonly LegendSlot[]
  /** No legend, as on a phone, whose rows stand around the chart. */
  bare?: boolean
  /** Fills its parent instead of the screen. */
  fill?: boolean
  /** Forces the log scale on, over the stored setting. */
  log?: boolean
}

/** A full-height chart screen with a forming bar, for stories. */
export function ChartStory({
  instrument = BTC,
  timeframe = '1d',
  candles,
  status = 'live',
  forming = true,
  feedStale = false,
  overlays,
  legendExtra,
  bare = false,
  fill = false,
  log = false,
}: ChartStoryProps) {
  const panes = useUi((s) => s.panes)
  const logScale = useUi((s) => s.logScale)
  const [store] = useState(() => {
    const s = createLiveTailStore()
    const last = candles.history.at(-1)
    if (forming && last) {
      const step = timeframe === '1d' ? 86_400 : timeframe === '1h' ? 3600 : 900
      s.dispatch({
        type: 'kline',
        bar: {
          ...last,
          time: (last.time + step) as Bar['time'],
          open: last.close,
          high: last.close * 1.004,
          low: last.close * 0.997,
          close: last.close * 1.002,
          spike: false,
        },
      })
    }
    return s
  })
  return (
    <div className={fill ? 'size-full' : 'h-dvh'}>
      <ChartView
        instrument={instrument}
        timeframe={timeframe}
        candles={candles}
        live={{ store, status }}
        panes={panes}
        logScale={log || logScale}
        feedStale={feedStale}
        overlays={overlays}
        legendExtra={legendExtra}
        bare={bare}
      />
    </div>
  )
}
