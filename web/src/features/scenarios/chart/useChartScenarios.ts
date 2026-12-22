import { useEffect, useMemo } from 'react'

import { SHOWN_COUNTS, useScenarios } from '@/features/scenarios/api'
import type { Scenario, Timeframe } from '@/lib/contract'
import { useUi } from '@/stores/ui'

export interface ChartScenarios {
  status: 'pending' | 'error' | 'success'
  error: unknown
  retry: () => void
  /** Every stored count of the timeframe, best first. */
  all: Scenario[]
  /** The best five. */
  top: Scenario[]
  /** `top` plus `extra`: what the chart draws. */
  shown: Scenario[]
  /** The selected count when it is stored, else rank 1. */
  highlighted: Scenario | null
  /** The highlighted count when it ranks below the top five (picked on the Scenarios screen). */
  extra: Scenario | null
  select: (id: string) => void
}

const NONE: Scenario[] = []

/** The chart's view of the wave counts: the picker and the layer share it. */
export function useChartScenarios(
  instrument: string | null,
  tf: Timeframe,
  { enabled }: { enabled: boolean },
): ChartScenarios {
  const query = useScenarios(instrument, tf, { enabled })
  const selection = useUi((s) => s.selection)
  const setOrder = useUi((s) => s.setScenarioOrder)

  const all = enabled ? (query.data ?? NONE) : NONE
  const top = useMemo(() => all.slice(0, SHOWN_COUNTS), [all])
  const selectedId = selection?.kind === 'scenario' ? selection.id : null
  const selected = selectedId ? all.find((s) => s.scenario_id === selectedId) : undefined
  const highlighted = selected ?? top[0] ?? null
  const extra = highlighted && !top.includes(highlighted) ? highlighted : null
  const shown = useMemo(() => (extra ? [...top, extra] : top), [top, extra])

  // [ and ] step through the top five; without a selection they start from rank 1.
  const topIds = useMemo(() => top.map((s) => s.scenario_id), [top])
  const first = top[0]?.scenario_id ?? null
  useEffect(() => {
    setOrder(topIds, first)
    return () => setOrder([], null)
  }, [setOrder, topIds, first])

  const refetch = query.refetch
  return {
    status: !enabled
      ? 'pending'
      : query.isError && !query.data
        ? 'error'
        : query.data
          ? 'success'
          : 'pending',
    error: query.error,
    retry: () => void refetch(),
    all,
    top,
    shown,
    highlighted,
    extra,
    select: (id) => useUi.getState().select({ kind: 'scenario', id }),
  }
}
