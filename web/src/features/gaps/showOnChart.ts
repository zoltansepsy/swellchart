import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'

import { useInstruments } from '@/features/instruments/instruments'
import { selectGap } from '@/features/gaps/api'
import { gapMarketFor } from '@/features/gaps/chart/markets'
import type { Timeframe } from '@/lib/contract'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

/** The instrument (and timeframe) that shows a gap. A null timeframe keeps the current one. */
export function chartTargetFor(
  gap: Gap,
  current: Instrument | undefined,
  instruments: readonly Instrument[],
): { instrument: string; timeframe: Timeframe | null } {
  if (gap.kind === 'fvg') return { instrument: gap.instrument, timeframe: gap.tf }
  // A BTC spot or perpetual chart already shows BTC CME gaps.
  if (current && gapMarketFor(current, instruments)?.key === gap.instrument) {
    return { instrument: current.key, timeframe: null }
  }
  return { instrument: gap.instrument, timeframe: null }
}

/** "Show on chart": switches instrument and timeframe when needed, opens the chart, selects the gap. */
export function useShowGapOnChart(): (gap: Gap) => void {
  const navigate = useNavigate()
  const client = useQueryClient()
  const instruments = useInstruments().data ?? []
  return (gap) => {
    const ui = useUi.getState()
    const current = instruments.find((i) => i.key === ui.instrument)
    const target = chartTargetFor(gap, current, instruments)
    if (target.instrument !== ui.instrument) ui.setInstrument(target.instrument)
    if (target.timeframe) ui.setTimeframe(target.timeframe)
    void navigate('/chart')
    // Last: switching instrument clears the selection.
    selectGap(client, gap)
    // The sheet would cover the chart; the selection stays.
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
  }
}
