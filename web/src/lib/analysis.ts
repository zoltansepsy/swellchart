/**
 * The analysis summary (GET /analysis/summary): every analysed timeframe of one instrument, the
 * copilot's main input. Mirrors backend/src/swellchart/api/analysis.py; change both together.
 * `*_pct` values are fractions: 0.01 means 1%. Times are ISO strings.
 */
import { api } from '@/lib/api'
import type { GapKind } from '@/lib/gaps'
import type {
  Degree,
  Direction,
  InvalidationGap,
  Pattern,
  Scenario,
  Timeframe,
} from '@/lib/contract'

export interface PriceNow {
  price: number
  /** The close of the newest non-spike 1m bar. */
  at: string
}

export interface TreeNode {
  scenario_id: string
  timeframe: Timeframe
  degree: Degree
  pattern: Pattern
  direction: Direction
  /** In the degree's notation, e.g. "wave 3 of (3) in progress". */
  position: string
  next_move: Direction
  score: number
  /** On its own timeframe, never a tree's. */
  relative_confidence: number
  rank: number | null
  /** The degree weight used in the tree score. */
  weight: number
}

export interface Tree {
  /** A weighted geometric mean of the nodes' scores: a ranking, not a probability. */
  score: number
  /** Of the lowest node. */
  next_move: Direction
  /** Covered, highest first. */
  timeframes: Timeframe[]
  /** Highest timeframe first. */
  nodes: TreeNode[]
}

export interface TimeframeSummary {
  timeframe: Timeframe
  as_of: string | null
  timed_out: boolean
  /** Coarse (higher) and medium (lower) degree. */
  degrees: [Degree, Degree]
  stored: number
  next_move: Direction | null
  /** The shown counts, best first, with parent_id and children. */
  scenarios: Scenario[]
  top_tree: Tree | null
}

export interface Conflict {
  higher_timeframe: Timeframe
  lower_timeframe: Timeframe
  higher_scenario_id: string
  lower_scenario_id: string
  higher_move: Direction
  lower_move: Direction
  via: 'tree' | 'top'
  summary: string
}

/** An open gap or FVG listed in a shown count's target zone. */
export interface ZoneGap {
  gap_id: number
  name: string
  kind: GapKind
  timeframe: Timeframe | null
  /** As matched: the spot equivalent for CME gaps (approximate); an FVG's middle. */
  level: number
  cme_level: number | null
  zone: [number, number] | null
  distance_pct: number | null
  scenario_ids: string[]
}

export interface InvalidationLevel {
  price: number
  distance_pct: number | null
  side: 'below' | 'above'
  outcome: 'invalidated' | 'superseded'
  rule: string
  scenario_id: string
  timeframe: Timeframe
  rank: number | null
  gaps_beyond: InvalidationGap[]
}

/** The best tree through one count (`focus` / `focus_tf`; UI·6). */
export interface FocusTree {
  /** The count the tree runs through. */
  scenario_id: string | null
  /** False: `focus` is not stored (at as_of), so `focus_tf`'s top count stood in. */
  requested: boolean
  tree: Tree | null
  /** The tree's counts (any rank), highest timeframe first; just the count itself without a tree. */
  scenarios: Scenario[]
}

export interface AnalysisSummary {
  instrument: string
  /** False for an instrument the wave engine does not run on. */
  analysed: boolean
  as_of: string | null
  price: PriceNow | null
  engine_version: string
  note: string
  /** The analysed timeframes, 1w first. */
  timeframes: TimeframeSummary[]
  trees: Tree[]
  conflicts: Conflict[]
  zone_gaps: ZoneGap[]
  invalidations: InvalidationLevel[]
  /** Only when `focus` or `focus_tf` was asked for. */
  focus?: FocusTree | null
}

export interface SummaryOptions {
  /** Replay: the counts as stored at this time, in unix seconds. */
  asOf?: number | null
  /** A scenario id: return the best tree through it. */
  focus?: string | null
  /** Fallback for `focus`: the top count of this timeframe. */
  focusTf?: Timeframe | null
}

export function analysisSummaryPath(instrument: string, opts: SummaryOptions = {}): string {
  const query = new URLSearchParams({ instrument })
  if (opts.asOf != null) query.set('as_of', new Date(opts.asOf * 1000).toISOString())
  if (opts.focus != null) query.set('focus', opts.focus)
  if (opts.focusTf != null) query.set('focus_tf', opts.focusTf)
  return `/analysis/summary?${query}`
}

export const fetchAnalysisSummary = (instrument: string, opts?: SummaryOptions) =>
  api<AnalysisSummary>(analysisSummaryPath(instrument, opts))
