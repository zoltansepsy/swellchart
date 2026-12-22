import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'

import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import { useInstruments } from '@/features/instruments/instruments'
import { selectGap } from '@/features/gaps/api'
import { gapMarketFor } from '@/features/gaps/chart/markets'
import { useGapNotice } from '@/features/gaps/notice'
import type { Timeframe } from '@/lib/contract'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

/** Why the chart cannot draw a gap, or null when it can. The chart draws tracked gaps with a zone. */
export function chartBlocker(gap: Gap): string | null {
  if (!gap.tracked || gap.direction === null || gap.zone_low === null || gap.zone_high === null) {
    return 'Fill state is not tracked yet for this gap.'
  }
  return null
}

const nowSeconds = () => Math.floor(Date.now() / 1000)

/** Whether a chart on `tf` can load bars back to `formed` (the load is capped at 50,000 bars). */
export function reaches(tf: Timeframe, formed: number, now: number): boolean {
  return formed >= now - MAX_LOADED_BARS * TF_SECONDS[tf]
}

/**
 * The instrument (and timeframe) that shows a gap. A null timeframe keeps the current one. A gap
 * that formed beyond the reach of the current timeframe moves a CME gap to 1d, or 1w when even 1d
 * cannot reach it (`note` says so); an FVG keeps its own timeframe.
 */
export function chartTargetFor(
  gap: Gap,
  current: Instrument | undefined,
  instruments: readonly Instrument[],
  o: { timeframe?: Timeframe; now?: number } = {},
): { instrument: string; timeframe: Timeframe | null; note: string | null } {
  if (gap.kind === 'fvg') return { instrument: gap.instrument, timeframe: gap.tf, note: null }
  // A BTC spot or perpetual chart already shows BTC CME gaps, at the spot level.
  const onSpot =
    current !== undefined &&
    gap.spot_equivalent !== null &&
    gapMarketFor(current, instruments)?.key === gap.instrument
  const instrument = onSpot ? current.key : gap.instrument
  let timeframe: Timeframe | null = null
  let note: string | null = null
  const now = o.now ?? nowSeconds()
  const formed = Math.floor(Date.parse(gap.formed_at) / 1000)
  const have = o.timeframe
  if (have && !reaches(have, formed, now)) {
    const next = (['1d', '1w'] as const).find((tf) => reaches(tf, formed, now))
    if (next && next !== have) {
      timeframe = next
      note = `Showing ${next}: this gap formed before the ${have} history reaches.`
    }
  }
  return { instrument, timeframe, note }
}

/**
 * "Show on chart": turns on the layer the gap belongs to, switches instrument and timeframe when
 * needed, opens the chart and selects the gap. Does nothing for a gap the chart cannot draw.
 */
export function useShowGapOnChart(): (gap: Gap) => void {
  const navigate = useNavigate()
  const client = useQueryClient()
  const instruments = useInstruments().data ?? []
  return (gap) => {
    if (chartBlocker(gap)) return
    const ui = useUi.getState()
    const current = instruments.find((i) => i.key === ui.instrument)
    const target = chartTargetFor(gap, current, instruments, { timeframe: ui.timeframe })
    if (gap.kind === 'fvg' ? !ui.showFvgs : !ui.showGaps) {
      useUi.setState(gap.kind === 'fvg' ? { showFvgs: true } : { showGaps: true })
    }
    if (target.instrument !== ui.instrument) ui.setInstrument(target.instrument)
    if (target.timeframe) ui.setTimeframe(target.timeframe)
    useGapNotice.getState().set(target.note)
    void navigate('/chart')
    // Last: switching instrument clears the selection.
    selectGap(client, gap)
    // The sheet would cover the chart; the selection stays.
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
  }
}
