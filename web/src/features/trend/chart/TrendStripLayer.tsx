import { useMemo } from 'react'

import { useSummaryLine } from '@/features/chart/overlays/hooks'
import { baseSymbol } from '@/features/gaps/chart/markets'
import { useTrendHistory } from '@/features/trend/api'
import { stripSpans, stripSummary, type StripTimeframe } from '@/features/trend/chart/strip'
import { TrendStripOverlay } from '@/features/trend/chart/TrendStripOverlay'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'

function Strip({ timeframe }: { timeframe: StripTimeframe }) {
  const { data } = useTrendHistory()
  const spans = useMemo(() => (data ? stripSpans(data, timeframe) : []), [data, timeframe])
  useSummaryLine('trend', data ? stripSummary(data) : null)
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
