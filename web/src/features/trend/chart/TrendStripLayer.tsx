import { useMemo } from 'react'

import { useChart, useSpots, useSummaryLine } from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { baseSymbol } from '@/features/gaps/chart/markets'
import { useTrendHistory } from '@/features/trend/api'
import { stripSpans, stripSummary, type StripTimeframe } from '@/features/trend/chart/strip'
import { stripName, TREND_ID } from '@/features/trend/chart/spots'
import { TrendStripOverlay } from '@/features/trend/chart/TrendStripOverlay'
import { label } from '@/features/help/terms'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'

function Strip({ timeframe }: { timeframe: StripTimeframe }) {
  const { data } = useTrendHistory()
  const spans = useMemo(() => (data ? stripSpans(data, timeframe) : []), [data, timeframe])
  const summary = data ? stripSummary(data) : null
  useSummaryLine('trend', summary)
  const { controller } = useChart()
  const drawn = spans.length > 0
  const spots = useMemo(
    () => (drawn ? [stripName(() => controller.chart.paneSize(0))] : []),
    [drawn, controller],
  )
  useSpots('trend', spots)
  const source = useMemo<MarkSource | null>(
    () =>
      drawn
        ? {
            group: 'Other',
            card: (id) =>
              id === TREND_ID
                ? {
                    name: label('trend-filter'),
                    term: 'trend-filter',
                    lines: summary ? [summary] : [],
                  }
                : null,
            list: () => [{ id: TREND_ID, price: null }],
          }
        : null,
    [drawn, summary],
  )
  useMarks('trend', source)
  return <TrendStripOverlay spans={spans} />
}

/** The filter's history under the daily and weekly chart of a Bitcoin market. */
export function TrendStripLayer({
  instrument,
  timeframe,
}: {
  instrument: Instrument
  timeframe: Timeframe
}) {
  if (baseSymbol(instrument.symbol) !== 'BTC') return null
  if (timeframe !== '1d' && timeframe !== '1w') return null
  return <Strip timeframe={timeframe} />
}
