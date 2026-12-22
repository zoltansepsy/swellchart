import type { QueryClient } from '@tanstack/react-query'

import { TF_SECONDS, type Bar, type CandleChunk } from '@/features/chart/candles'
import { summaryKeys, type SummaryResult } from '@/features/mtf/summary'
import type { AnalysisSummary, Conflict, FocusTree, Tree, TimeframeSummary } from '@/lib/analysis'
import type { Direction, Scenario, Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { nextMove } from '@/features/scenarios/tree'

/** A CME instrument has no live stream, so grid stories open no sockets. */
export const MTF_INSTRUMENT = 'BTC@cme-continuous'
export const MTF_TIMEFRAMES: readonly Timeframe[] = ['1w', '1d', '4h', '1h', '15m']
const TOP_SHOWN = 5

const cache = new Map<string, Bar[]>()

/** Bars of a coarser timeframe from finer ones, on the coarser timeframe's grid. */
export function resample(bars: readonly Bar[], tf: Timeframe): Bar[] {
  const step = TF_SECONDS[tf]
  const out: Bar[] = []
  for (const bar of bars) {
    // Weekly bars open on Monday, as the backend's do (the epoch was a Thursday).
    const offset = tf === '1w' ? 4 * 86_400 : 0
    const time = (Math.floor((bar.time - offset) / step) * step + offset) as Bar['time']
    const last = out[out.length - 1]
    if (last && last.time === time) {
      last.high = Math.max(last.high, bar.high)
      last.low = Math.min(last.low, bar.low)
      last.close = bar.close
      last.volume += bar.volume
    } else out.push({ ...bar, time })
  }
  return out
}

/**
 * Bars for every timeframe from one 15m series, so prices agree across the charts: about 250
 * days of 15m bars ending before 2026-12-21 00:00 UTC.
 */
export function mtfBars(): Record<Timeframe, Bar[]> {
  const key = 'mtf'
  if (!cache.has(key)) {
    const fine = fixtureBars({ count: 24_000, tf: '15m', start: 90_000, volatility: 0.004 })
    for (const tf of MTF_TIMEFRAMES)
      cache.set(`${key}|${tf}`, tf === '15m' ? fine : resample(fine, tf))
    cache.set(key, fine)
  }
  return Object.fromEntries(MTF_TIMEFRAMES.map((tf) => [tf, cache.get(`${key}|${tf}`)!])) as Record<
    Timeframe,
    Bar[]
  >
}

/** Two trees across the timeframes. Main: 1w-1, 1d-1, 4h-1, 1h-2, 15m-1. Other: 1d-2, 4h-2, 1h-1. */
export const MAIN_TREE = ['scn-1w-1', 'scn-1d-1', 'scn-4h-1', 'scn-1h-2', 'scn-15m-1'] as const
export const OTHER_TREE = ['scn-1d-2', 'scn-4h-2', 'scn-1h-1'] as const

export function mtfScenarios(instrument = MTF_INSTRUMENT): Record<Timeframe, Scenario[]> {
  const bars = mtfBars()
  const all = Object.fromEntries(
    MTF_TIMEFRAMES.map((tf) => [tf, fixtureScenarios({ bars: bars[tf], tf, instrument })]),
  ) as Record<Timeframe, Scenario[]>
  const find = (id: string) =>
    MTF_TIMEFRAMES.flatMap((tf) => all[tf]).find((s) => s.scenario_id === id)
  for (const chain of [MAIN_TREE, OTHER_TREE]) {
    chain.forEach((id, i) => {
      const s = find(id)
      const parent = chain[i - 1]
      if (!s) return
      s.parent_id = parent ?? null
      const up = parent ? find(parent) : undefined
      if (up) up.children = [...up.children, id]
    })
  }
  return all
}

function treeOf(ids: readonly string[], all: Record<Timeframe, Scenario[]>): Tree | null {
  const nodes = ids
    .map((id) => MTF_TIMEFRAMES.flatMap((tf) => all[tf]).find((s) => s.scenario_id === id))
    .filter((s): s is Scenario => s !== undefined)
  if (nodes.length === 0) return null
  return {
    score: 0.62,
    next_move: nextMove(nodes[nodes.length - 1]!),
    timeframes: nodes.map((s) => s.timeframe),
    nodes: nodes.map((s) => ({
      scenario_id: s.scenario_id,
      timeframe: s.timeframe,
      degree: s.degree,
      pattern: s.pattern,
      direction: s.direction,
      position: s.position,
      next_move: nextMove(s),
      score: s.score,
      relative_confidence: s.relative_confidence,
      rank: s.rank ?? null,
      weight: 1.5,
    })),
  }
}

/** The tree (in highest-first order) that holds `id`: the main one, the other one, or itself. */
export function treeIdsThrough(id: string): readonly string[] {
  if ((MAIN_TREE as readonly string[]).includes(id)) return MAIN_TREE
  if ((OTHER_TREE as readonly string[]).includes(id)) return OTHER_TREE
  return [id]
}

const CONFLICTS: Conflict[] = [
  {
    higher_timeframe: '4h',
    lower_timeframe: '1h',
    higher_scenario_id: 'scn-4h-1',
    lower_scenario_id: 'scn-1h-1',
    higher_move: 'down',
    lower_move: 'up',
    via: 'top',
    summary:
      '4h top count (wave 4 in progress) implies down on 1h; 1h top count (wave 2 in progress) implies up and is not nested in it',
  },
  {
    higher_timeframe: '1d',
    lower_timeframe: '4h',
    higher_scenario_id: 'scn-1d-1',
    lower_scenario_id: 'scn-4h-2',
    higher_move: 'up',
    lower_move: 'down',
    via: 'tree',
    summary:
      '1d top count (wave 3 in progress) has a 4h count in its tree implying up; 4h top count implies down and is not nested in it',
  },
  {
    higher_timeframe: '1h',
    lower_timeframe: '15m',
    higher_scenario_id: 'scn-1h-1',
    lower_scenario_id: 'scn-15m-1',
    higher_move: 'up',
    lower_move: 'down',
    via: 'top',
    summary:
      '1h top count (wave 2 in progress) implies up on 15m; 15m top count (wave C in progress) implies down and is not nested in it',
  },
]

interface SummaryOptions {
  /** Replay: unix seconds. Counts that began after it are left out and later waves cut. */
  asOf?: number | null
  /** The count the tree runs through; default: the top 1d count. */
  focus?: string | null
  conflicts?: 0 | 1 | 3
  analysed?: boolean
  instrument?: string
}

/** The wave counts as they stood at `t` (unix seconds): later counts out, later waves cut. */
export function scenariosAt(list: Scenario[], t: number): Scenario[] {
  const iso = new Date(t * 1000).toISOString().replace('.000Z', 'Z')
  const out: Scenario[] = []
  for (const s of list) {
    const first = s.waves[0]?.start.ts
    if (!first || Date.parse(first) / 1000 > t) continue
    const waves = s.waves
      .filter((w) => w.start.ts && Date.parse(w.start.ts) / 1000 <= t)
      .map((w) =>
        w.end.ts && Date.parse(w.end.ts) / 1000 > t
          ? { ...w, end: { ...w.end, ts: iso, provisional: true }, confirmed: false }
          : w,
      )
    out.push({ ...s, waves, as_of: iso })
  }
  return out.map((s, i) => ({ ...s, rank: i + 1 }))
}

export function mtfSummary({
  asOf = null,
  focus,
  conflicts = 1,
  analysed = true,
  instrument = MTF_INSTRUMENT,
}: SummaryOptions = {}): AnalysisSummary {
  const base: AnalysisSummary = {
    instrument,
    analysed,
    as_of: null,
    price: { price: 94_250, at: '2026-12-21T14:59:00Z' },
    engine_version: 'test',
    note: 'Scores rank the current counts; they are not probabilities.',
    timeframes: [],
    trees: [],
    conflicts: [],
    zone_gaps: [],
    invalidations: [],
  }
  if (!analysed) return { ...base, price: base.price }
  let all = mtfScenarios(instrument)
  if (asOf !== null) {
    all = Object.fromEntries(
      MTF_TIMEFRAMES.map((tf) => [tf, scenariosAt(all[tf], asOf)]),
    ) as Record<Timeframe, Scenario[]>
  }
  const timeframes: TimeframeSummary[] = MTF_TIMEFRAMES.map((tf) => {
    const list = all[tf]
    const top = list.find((s) => s.rank === 1)
    return {
      timeframe: tf,
      as_of: list[0]?.as_of ?? null,
      timed_out: false,
      degrees: ['Intermediate', 'Minor'],
      stored: list.length,
      next_move: top ? nextMove(top) : null,
      scenarios: list.slice(0, TOP_SHOWN),
      top_tree: null,
    }
  })
  const requested = focus ?? 'scn-1d-1'
  const ids = treeIdsThrough(requested).filter((id) =>
    MTF_TIMEFRAMES.some((tf) => all[tf].some((s) => s.scenario_id === id)),
  )
  const tree = treeOf(ids, all)
  const focusTree: FocusTree = {
    scenario_id: ids.includes(requested) ? requested : (ids[0] ?? null),
    requested: ids.includes(requested),
    tree,
    scenarios: ids
      .map((id) => MTF_TIMEFRAMES.flatMap((tf) => all[tf]).find((s) => s.scenario_id === id))
      .filter((s): s is Scenario => s !== undefined),
  }
  const shownConflicts = conflicts === 0 ? [] : CONFLICTS.slice(0, conflicts === 1 ? 1 : 3)
  return {
    ...base,
    as_of: timeframes[0]?.as_of ?? null,
    timeframes,
    trees: tree ? [tree] : [],
    conflicts: shownConflicts,
    focus: focusTree,
  }
}

function chunk(bars: readonly Bar[]): CandleChunk {
  const page = bars.slice(-1000)
  return {
    bars: [...page],
    hasMore: bars.length > page.length,
    oldestTs: page[0] ? new Date(page[0].time * 1000).toISOString() : null,
  }
}

/** Seeds one timeframe's candle queries as `useCandles` reads them (a first page, the recent bars). */
export function seedCandles(
  client: QueryClient,
  instrument: string,
  tf: Timeframe,
  bars: readonly Bar[],
) {
  const first = chunk(bars)
  client.setQueryData([...queryKeys.candles, instrument, tf, 'history'], {
    pages: [first],
    pageParams: [{ end: null, limit: 1000 }],
  })
  client.setQueryData([...queryKeys.candles, instrument, tf, 'recent'], {
    bars: bars.slice(-200),
    hasMore: false,
    oldestTs: null,
  })
}

interface SeedOptions extends SummaryOptions {
  /** The main timeframe the grid asks the summary for (its `focus_tf`); null: none (the strip). */
  timeframe?: Timeframe | null
  selected?: string | null
  /** The replay time the as-of summary is seeded for. */
  replayAt?: number | null
  /** 'pending' never answers; 'error' fails. */
  summaryState?: 'ready' | 'pending' | 'error'
}

/** Candle queries for every timeframe and the analysis summary, live and (for replay) as of a time. */
export function seedMtf(
  client: QueryClient,
  {
    timeframe = '1d',
    selected = null,
    replayAt = null,
    summaryState = 'ready',
    ...summary
  }: SeedOptions = {},
) {
  const instrument = summary.instrument ?? MTF_INSTRUMENT
  const bars = mtfBars()
  for (const tf of MTF_TIMEFRAMES) seedCandles(client, instrument, tf, bars[tf])
  const key =
    replayAt === null
      ? summaryKeys.live(instrument, selected, timeframe)
      : summaryKeys.asOf(instrument, replayAt, selected, timeframe)
  if (summaryState === 'pending') {
    void client.prefetchQuery({ queryKey: key, queryFn: () => new Promise<never>(() => {}) })
    return
  }
  if (summaryState === 'error') {
    client.setQueryDefaults(key, { retry: false })
    void client.prefetchQuery({
      queryKey: key,
      queryFn: () => Promise.reject(new Error('The analysis could not be loaded')),
    })
    return
  }
  const result: SummaryResult = {
    asOf: replayAt,
    summary: mtfSummary({ ...summary, asOf: replayAt, focus: selected ?? undefined }),
  }
  client.setQueryData(key, result)
}

export type { Direction }
