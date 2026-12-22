import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'

import { refKey, type Citations } from '@/features/copilot/panel/citationContext'
import { fetchGap, findCachedGap, gapKeys, GapNotFoundError } from '@/features/gaps/api'
import { chartBlocker, chartTargetFor, useShowGapOnChart } from '@/features/gaps/showOnChart'
import { useInstruments } from '@/features/instruments/instruments'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { planKeys } from '@/features/plans/api'
import { chartInstrumentFor, useShowPlanOnChart } from '@/features/plans/showOnChart'
import { useCountActions } from '@/features/scenarios/actions'
import { scenarioDetailPath, scenarioKeys, type ScenarioDetail } from '@/features/scenarios/api'
import { api, ApiError } from '@/lib/api'
import type { CopilotRef } from '@/lib/copilot'
import { describeError } from '@/lib/errors'
import type { Gap } from '@/lib/gaps'
import { fetchPlan } from '@/lib/plans'
import { useUi } from '@/stores/ui'

/** Why a citation could not be shown on the chart. */
export type CitationProblem =
  | { kind: 'missing'; ref: CopilotRef }
  | { kind: 'not-drawn'; ref: CopilotRef; reason: string }
  | { kind: 'error'; ref: CopilotRef; text: string }

const ENDED = 'This count is no longer current, so the chart does not draw it.'
const notWatched = (noun: string) =>
  `This ${noun}'s market is not on the watchlist, so the chart does not draw it.`

/** After a selection: the chat stays on top beside the chart; on phone it makes way for the chart. */
function makeWay() {
  const ui = useUi.getState()
  if (ui.layoutMode === 'phone') {
    ui.setDetailSheetOpen(false)
    ui.setCopilotOpen(false)
  } else ui.raiseCopilot()
}

/** Looks up what the chips of one message cite, only when pressed, and selects it on the chart. */
export function useOpenCitation() {
  const client = useQueryClient()
  const count = useCountActions()
  const showGap = useShowGapOnChart()
  const showPlan = useShowPlanOnChart()
  const instruments = useInstruments().data ?? []
  const [busy, setBusy] = useState<string | null>(null)
  const [missing, setMissing] = useState<ReadonlySet<string>>(new Set())
  const [problem, setProblem] = useState<CitationProblem | null>(null)
  const running = useRef(false)
  const alive = useRef(true)
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  /** True also while the watchlist is not known: nothing replaces the chart's market then. */
  const watched = (key: string) =>
    instruments.length === 0 || instruments.some((i) => i.key === key)

  async function show(ref: CopilotRef): Promise<CitationProblem | null> {
    const { id } = ref
    if (ref.kind === 'plan') {
      const n = Number(id)
      if (!/^\d+$/.test(id) || !Number.isSafeInteger(n)) return { kind: 'missing', ref }
      const plan = await client.fetchQuery({
        queryKey: planKeys.one(id),
        queryFn: ({ signal }) => fetchPlan(n, signal),
        staleTime: 30_000,
        retry: false,
      })
      if (!alive.current) return null
      if (chartInstrumentFor(plan, useUi.getState().instrument, instruments) === null) {
        return { kind: 'not-drawn', ref, reason: notWatched('plan') }
      }
      showPlan(plan)
      makeWay()
      return null
    }
    if (ref.kind === 'scenario') {
      const { scenario } = await client.fetchQuery({
        queryKey: scenarioKeys.detail(id),
        queryFn: () => api<ScenarioDetail>(scenarioDetailPath(id)),
        staleTime: 30_000,
        retry: false,
      })
      if (!alive.current) return null
      if (scenario.current === false) return { kind: 'not-drawn', ref, reason: ENDED }
      if (!watched(scenario.instrument)) {
        return { kind: 'not-drawn', ref, reason: notWatched('count') }
      }
      useReplay.getState().exit()
      if (!useUi.getState().showScenarios) useUi.getState().toggleScenarios()
      count.showOnChart(scenario)
      makeWay()
      return null
    }
    if (!/^\d+$/.test(id)) return { kind: 'missing', ref }
    const gap: Gap =
      findCachedGap(client, id) ??
      (await client.fetchQuery<Gap>({
        queryKey: gapKeys.one(id),
        queryFn: () => fetchGap(id),
        staleTime: 30_000,
        retry: false,
      }))
    if (!alive.current) return null
    const current = instruments.find((i) => i.key === useUi.getState().instrument)
    // The market the chart would switch to: an unwatched one is replaced by the default at once.
    const { instrument } = chartTargetFor(gap, current, instruments)
    const blocker = chartBlocker(gap) ?? (watched(instrument) ? null : notWatched('gap'))
    if (blocker) {
      // The details, opened from the line below the message, need it under its own key.
      client.setQueryData(gapKeys.one(id), gap)
      return { kind: 'not-drawn', ref, reason: blocker }
    }
    useReplay.getState().exit()
    const ui = useUi.getState()
    // The 2 × 2 grid draws no gaps.
    if (ui.layoutMode === 'desktop' && ui.chartLayout === 'grid') ui.setChartLayout('single')
    showGap(gap)
    makeWay()
    return null
  }

  async function open(ref: CopilotRef) {
    if (running.current) return
    running.current = true
    setBusy(refKey(ref))
    setProblem(null)
    let found: CitationProblem | null
    try {
      found = await show(ref)
    } catch (error) {
      found =
        error instanceof GapNotFoundError || (error instanceof ApiError && error.status === 404)
          ? { kind: 'missing', ref }
          : { kind: 'error', ref, text: describeError(error).detail }
    }
    running.current = false
    if (!alive.current) return
    setBusy(null)
    setProblem(found)
    if (found?.kind === 'missing') setMissing((set) => new Set(set).add(refKey(ref)))
  }

  /** For a count or gap the chart does not draw: its details take the right edge. */
  function showDetails(ref: CopilotRef) {
    useUi.getState().select({ kind: ref.kind, id: ref.id })
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setCopilotOpen(false)
  }

  const citations = useMemo<Citations>(
    () => ({ open: (ref) => void open(ref), busy, missing }),
    // `open` reads only stable things and refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [busy, missing],
  )
  return { citations, problem, showDetails }
}
