import { useNavigate } from 'react-router'

import { useGapNotice } from '@/features/gaps/notice'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { useMoveFocus } from '@/features/news/moves/focus'
import type { PriceMove } from '@/lib/moves'
import { useUi } from '@/stores/ui'

/**
 * "Show on chart": the market the move was seen on, on 15m, scrolled to the move with its card
 * open (`MovesLayer` does that part once the chart has its candles).
 */
export function useShowMoveOnChart(): (move: PriceMove) => void {
  const navigate = useNavigate()
  return (move) => {
    useReplay.getState().exit()
    const ui = useUi.getState()
    if (ui.chartLayout !== 'single') ui.setChartLayout('single')
    ui.setInstrument(move.instrument)
    ui.setTimeframe('15m')
    // A selected gap or plan and a road map's fit would move the view elsewhere. A notice about a
    // gap shown before would stand there too.
    useUi.setState({ selection: null, roadMapFit: null, showMoves: true })
    useGapNotice.getState().set(null)
    useMoveFocus.getState().set(move)
    void navigate('/chart')
    // The sheet would cover the chart.
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
  }
}
