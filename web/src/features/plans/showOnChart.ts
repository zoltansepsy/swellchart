import { useQueryClient } from '@tanstack/react-query'
import { useNavigate } from 'react-router'

import { useInstruments } from '@/features/instruments/instruments'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { selectPlan } from '@/features/plans/api'
import type { Instrument } from '@/lib/market'
import type { Plan } from '@/lib/plans'
import { useUi } from '@/stores/ui'

/**
 * The chart that shows a plan: the current one when it is the perpetual or the analysed series,
 * else the perpetual (what the plan trades), else the analysed series; null when neither is
 * watched.
 */
export function chartInstrumentFor(
  plan: Plan,
  current: string | null,
  instruments: readonly Instrument[],
): string | null {
  const watched = (key: string) => instruments.some((i) => i.key === key)
  const markets = [plan.instrument, plan.analysis_instrument]
  if (current !== null && markets.includes(current) && watched(current)) return current
  return markets.find(watched) ?? null
}

/**
 * "Show on chart": the plan's market and timeframe on the single live chart (the only one that
 * draws plans, so a replay ends and the 2 × 2 grid gives way to it), with the plan selected.
 */
export function useShowPlanOnChart(): (plan: Plan) => void {
  const navigate = useNavigate()
  const client = useQueryClient()
  const instruments = useInstruments().data ?? []
  return (plan) => {
    const ui = useUi.getState()
    const key = chartInstrumentFor(plan, ui.instrument, instruments)
    if (key === null) return
    useReplay.getState().exit()
    if (ui.chartLayout !== 'single') ui.setChartLayout('single')
    if (key !== ui.instrument) ui.setInstrument(key)
    ui.setTimeframe(plan.timeframe)
    void navigate('/chart')
    // Last: switching instrument clears the selection.
    selectPlan(client, plan)
    // The sheet would cover the chart; the selection stays.
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
  }
}
