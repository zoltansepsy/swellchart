import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import { TF_SECONDS } from '@/features/chart/candles'
import { effectiveTime, stepTimeframe } from '@/features/mtf/replay/domain'
import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'
import { useReplayDomain } from '@/features/mtf/replay/useReplayDomain'
import { gridTimeframes } from '@/features/mtf/timeframes'
import {
  cellScenarios,
  summaryQuery,
  useAnalysisSummary,
  usableAt,
  type CellCounts,
  type SummaryResult,
} from '@/features/mtf/summary'
import { scenarioKeys, type ScenarioDetail } from '@/features/scenarios/api'
import type { AnalysisSummary } from '@/lib/analysis'
import type { Scenario, Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { TIMEFRAMES, useUi } from '@/stores/ui'

/** A slider drag settles after this long; a one-bar step does not wait. */
const SCRUB_MS = 150

/**
 * The time to ask the analysis for: a step to the next bar or a change of step timeframe at once,
 * a drag once it rests. The counts drawn are still guarded by the real replay time (`usableAt`).
 */
function useScrubTime(time: number | null, stepTf: Timeframe): number | null {
  const [settled, setSettled] = useState({ time, stepTf })
  const immediate =
    time === null ||
    settled.time === null ||
    settled.stepTf !== stepTf ||
    Math.abs(time - settled.time) <= TF_SECONDS[stepTf]
  useEffect(() => {
    const id = setTimeout(() => setSettled({ time, stepTf }), immediate ? 0 : SCRUB_MS)
    return () => clearTimeout(id)
  }, [time, stepTf, immediate])
  return immediate ? time : settled.time
}

/** The selected count, from what is already cached (nothing is fetched for it). */
function findCached(
  client: ReturnType<typeof useQueryClient>,
  instrument: string,
  id: string | null,
): Scenario | null {
  if (id === null) return null
  const detail = client.getQueryData<ScenarioDetail>(scenarioKeys.detail(id))
  if (detail) return detail.scenario
  const cached = client.getQueriesData<SummaryResult>({
    queryKey: [...queryKeys.analysis, 'summary', instrument],
  })
  for (const [, data] of cached) {
    const frames = data?.summary.timeframes.flatMap((t) => t.scenarios) ?? []
    const found = [...frames, ...(data?.summary.focus?.scenarios ?? [])].find(
      (s) => s.scenario_id === id,
    )
    if (found) return found
  }
  return null
}

export interface MtfModel {
  tfs: Timeframe[]
  main: Timeframe
  selectedId: string | null
  showScenarios: boolean
  replayActive: boolean
  /** The replay time; null live, and before replay has its first time. */
  time: number | null
  stepTf: Timeframe
  domain: number[]
  /** The summary that may be drawn now (see `usableAt`), or null. */
  summary: AnalysisSummary | null
  status: 'pending' | 'error' | 'success'
  retry: () => void
  counts: (tf: Timeframe) => CellCounts | null
  focusNote: string | null
  prefetch: (t: number) => void
}

/** What the grid and the replayed single chart share: the one summary, replay time and domain. */
export function useMtfModel(instrument: Instrument, grid: boolean): MtfModel {
  const client = useQueryClient()
  const key = instrument.key
  const main = useUi((s) => s.timeframe)
  const selection = useUi((s) => s.selection)
  const showScenarios = useUi((s) => s.showScenarios)
  const selectedId = selection?.kind === 'scenario' ? selection.id : null
  const tfs = useMemo(() => (grid ? gridTimeframes(main) : [main]), [grid, main])
  const replayActive = useReplay(replayActiveFor(key))
  const stored = useReplay((s) => (replayActive ? s.time : null))

  const stepTf = stepTimeframe({
    selected: findCached(client, key, selectedId),
    visible: tfs,
    main,
  })
  const domain = useReplayDomain(replayActive ? key : null, stepTf, selectedId)
  // The one replay time everything uses: charts, summary, labels (the replay bar derives the same).
  const time = stored === null ? null : effectiveTime(domain, stored)
  const asked = useScrubTime(time, stepTf)

  const query = useAnalysisSummary(key, {
    asOf: replayActive ? asked : null,
    focus: selectedId,
    focusTf: main,
    enabled: showScenarios && (!replayActive || asked !== null),
  })
  const summary = showScenarios ? usableAt(query.data, replayActive ? time : null) : null
  const status = summary ? 'success' : query.isError && !query.data ? 'error' : 'pending'

  // One object per timeframe per summary: the layers redraw only when their counts change.
  const all = useMemo(
    () =>
      summary
        ? new Map(TIMEFRAMES.map((tf) => [tf, cellScenarios(summary, tf, selectedId)] as const))
        : null,
    [summary, selectedId],
  )

  const refetch = query.refetch
  const prefetch = (t: number) =>
    void client.prefetchQuery(summaryQuery(key, { asOf: t, focus: selectedId, focusTf: main }))

  const focus = summary?.focus
  const focusNote =
    selectedId !== null && focus && !focus.requested
      ? replayActive
        ? "The selected count is not stored at this time; showing the main timeframe's top tree."
        : "The selected count is not stored now; showing the main timeframe's top tree."
      : null

  return {
    tfs,
    main,
    selectedId,
    showScenarios,
    replayActive,
    time,
    stepTf,
    domain,
    summary,
    status,
    retry: () => void refetch(),
    counts: (tf) => all?.get(tf) ?? null,
    focusNote,
    prefetch,
  }
}

/** [ and ] step through the main chart's top counts, and the focus tree follows the selection. */
export function useMainScenarioOrder(counts: CellCounts | null) {
  const topIds = useMemo(
    () => (counts ? counts.shown.slice(0, 5).map((s) => s.scenario_id) : []),
    [counts],
  )
  const idsKey = topIds.join(',')
  const first = topIds[0] ?? null
  const ids = useRef(topIds)
  useEffect(() => {
    ids.current = topIds
  })
  useEffect(() => {
    useUi.getState().setScenarioOrder(ids.current, first)
    return () => useUi.getState().setScenarioOrder([], null)
  }, [idsKey, first])
}
