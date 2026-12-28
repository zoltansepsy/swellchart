import { useNavigate } from 'react-router'

import { useGapNotice } from '@/features/gaps/notice'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { useUi } from '@/stores/ui'

/**
 * "Show on chart": the market the move was seen on, on 15m. The chart cannot be opened at a time
 * of the past yet, so it shows its newest candles.
 */
export function useShowMarketOnChart(): (instrument: string) => void {
  const navigate = useNavigate()
  return (instrument) => {
    useReplay.getState().exit()
    const ui = useUi.getState()
    if (ui.chartLayout !== 'single') ui.setChartLayout('single')
    ui.setInstrument(instrument)
    ui.setTimeframe('15m')
    // The chart scrolls to a selected gap or plan, and fits a road map: it would not be at its
    // newest candles. A notice about a gap shown before would stand there too.
    useUi.setState({ selection: null, roadMapFit: null })
    useGapNotice.getState().set(null)
    void navigate('/chart')
    // The sheet would cover the chart.
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
  }
}
