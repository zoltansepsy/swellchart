import { keepPreviousData, useQuery, type UseQueryResult } from '@tanstack/react-query'

import { fetchAnalysisSummary, type AnalysisSummary, type Conflict } from '@/lib/analysis'
import type { Direction, Scenario, Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'
import { conflictsFor } from '@/features/mtf/conflicts'

/** A summary and the time it was asked for (null: the live one). */
export interface SummaryResult {
  asOf: number | null
  summary: AnalysisSummary
}

export const summaryKeys = {
  live: (instrument: string, focus: string | null, focusTf: Timeframe | null) =>
    [...queryKeys.analysis, 'summary', instrument, { focus, focusTf }] as const,
  /**
   * Replay summaries live under their own root: stored history does not change, so a realtime
   * event must not refetch them.
   */
  asOf: (instrument: string, asOf: number, focus: string | null, focusTf: Timeframe | null) =>
    ['replay', 'summary', instrument, asOf, { focus, focusTf }] as const,
}

interface SummaryOptions {
  asOf: number | null
  focus: string | null
  focusTf: Timeframe | null
  enabled: boolean
}

export function summaryQuery(instrument: string, o: Omit<SummaryOptions, 'enabled'>) {
  return {
    queryKey:
      o.asOf === null
        ? summaryKeys.live(instrument, o.focus, o.focusTf)
        : summaryKeys.asOf(instrument, o.asOf, o.focus, o.focusTf),
    queryFn: async (): Promise<SummaryResult> => ({
      asOf: o.asOf,
      summary: await fetchAnalysisSummary(instrument, o),
    }),
    ...(o.asOf === null ? { staleTime: 30_000 } : { staleTime: 5 * 60_000, gcTime: 2 * 60_000 }),
  }
}

/**
 * One analysis summary for every chart on screen. The live one refreshes every minute and on
 * scenario events (they invalidate the `analysis` root); a replay one is cached under its time.
 */
export function useAnalysisSummary(
  instrument: string | null,
  o: SummaryOptions,
): UseQueryResult<SummaryResult> {
  return useQuery({
    ...summaryQuery(instrument ?? '', o),
    ...(o.asOf === null ? { refetchInterval: 60_000 } : {}),
    placeholderData: keepPreviousData,
    enabled: o.enabled && instrument !== null,
  })
}

/**
 * The summary that may be drawn at `t` (null: now). `keepPreviousData` can hand over a result
 * asked for another time; scrubbing backward must never draw one from later than `t`, and the live
 * view never draws a replay one.
 */
export function usableAt(r: SummaryResult | undefined, t: number | null): AnalysisSummary | null {
  if (!r) return null
  if (t === null) return r.asOf === null ? r.summary : null
  return r.asOf !== null && r.asOf <= t ? r.summary : null
}

export interface CellCounts {
  /** The top counts, plus the highlighted one when it ranks lower. */
  shown: Scenario[]
  highlighted: Scenario | null
  /** Counts stored for the timeframe. */
  total: number
  /** The highlighted tree has a count on this timeframe. */
  inTree: boolean
  nextMove: Direction | null
  conflicts: Conflict[]
  /** When the timeframe's counts were last computed (ISO), at most the replay time. */
  asOf: string | null
}

/** What one chart of the grid draws, from the one summary. Null: the timeframe is not analysed. */
export function cellScenarios(
  summary: AnalysisSummary,
  tf: Timeframe,
  selectedId: string | null,
): CellCounts | null {
  const frame = summary.timeframes.find((t) => t.timeframe === tf)
  if (!frame) return null
  const top = frame.scenarios
  const inTop = selectedId === null ? undefined : top.find((s) => s.scenario_id === selectedId)
  const inTree = summary.focus?.scenarios.find((s) => s.timeframe === tf) ?? null
  const highlighted = inTop ?? inTree
  const shown =
    highlighted && !top.some((s) => s.scenario_id === highlighted.scenario_id)
      ? [...top, highlighted]
      : top
  return {
    shown,
    highlighted,
    total: frame.stored,
    inTree: highlighted !== null,
    nextMove: frame.next_move,
    conflicts: conflictsFor(summary.conflicts, tf),
    asOf: frame.as_of,
  }
}
