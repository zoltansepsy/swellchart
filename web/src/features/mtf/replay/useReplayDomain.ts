import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo } from 'react'

import { withTail } from '@/features/chart/candles'
import { useCandles } from '@/features/chart/useCandles'
import { initialReplayTime, replayDomain } from '@/features/mtf/replay/domain'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { scenarioKeys, type ScenarioDetail } from '@/features/scenarios/api'
import type { Timeframe } from '@/lib/contract'

/**
 * The replay slider's points: the closes of the last 1,000 closed bars of the step timeframe,
 * from the cached candles (it opens no stream). Sets the start time once the domain is ready.
 * With no instrument (replay is off) it does nothing.
 */
export function useReplayDomain(
  instrument: string | null,
  stepTf: Timeframe,
  selectedId: string | null,
): number[] {
  const queryClient = useQueryClient()
  const candles = useCandles(instrument, stepTf, { live: false })
  const now = useReplay((s) => s.now)
  const time = useReplay((s) => s.time)
  const domain = useMemo(
    () =>
      now === null ? [] : replayDomain(withTail(candles.history, candles.recent), stepTf, now),
    [candles.history, candles.recent, stepTf, now],
  )
  useEffect(() => {
    if (instrument === null || time !== null || domain.length === 0) return
    const detail = selectedId
      ? queryClient.getQueryData<ScenarioDetail>(scenarioKeys.detail(selectedId))
      : undefined
    const start = initialReplayTime(domain, detail)
    if (start !== null) useReplay.getState().setTime(start)
  }, [instrument, time, domain, selectedId, queryClient])
  return domain
}
