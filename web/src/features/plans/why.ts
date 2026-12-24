/** Why the Open list is empty, from what is already served. Pure. */
import type { AnalysisSummary } from '@/lib/analysis'
import type { AnalysisSettings, RiskSettings } from '@/lib/settings'

export type WhyNoPlans =
  /** The settings or the followed list are still being read. */
  | { kind: 'loading' }
  /** Whether a market with plans is followed could not be read. */
  | { kind: 'unknown' }
  | { kind: 'not_following' }
  /** A market is followed, and nothing more can be said (yet). */
  | { kind: 'general' }
  | { kind: 'likelihood'; minimum: number; best: number; stored: number }
  | { kind: 'waiting'; minimum: number; rewardToRisk: number; opposing: number | null }

export function whyNoPlans({
  risk,
  analysis,
  followed,
  summary,
}: {
  risk: RiskSettings | undefined
  analysis: AnalysisSettings | undefined
  followed: readonly string[] | undefined
  /** Null: the counts are not here. */
  summary: AnalysisSummary | null
}): WhyNoPlans {
  if (!analysis || !followed) return { kind: 'unknown' }
  if (!followsPlanMarket(analysis, followed)) return { kind: 'not_following' }
  if (!risk) return { kind: 'general' }
  const minimum = risk.min_relative_confidence
  const waiting: WhyNoPlans = {
    kind: 'waiting',
    minimum,
    rewardToRisk: risk.min_reward_to_risk,
    opposing: risk.propose_counter_trend ? null : risk.max_opposing_confidence,
  }
  if (!countsMatter(risk, analysis)) return waiting
  if (!summary) return { kind: 'general' }
  const shares = summary.timeframes.flatMap((t) => t.scenarios.map((s) => s.relative_confidence))
  if (shares.length > 0) {
    const best = Math.max(...shares)
    const stored = analysis.waves.stored_per_timeframe
    if (best < minimum - 1e-9) return { kind: 'likelihood', minimum, best, stored }
  }
  return waiting
}

/** Plans are made for members who follow the wave series or the perpetual. */
export const followsPlanMarket = (analysis: AnalysisSettings, followed: readonly string[]) =>
  followed.includes(analysis.data.wave_series_btc) ||
  followed.includes(analysis.data.plan_instrument)

/**
 * The best of at most `stored_per_timeframe` counts always has at least one share of that many: a
 * minimum up to it needs no look at the counts.
 */
export const countsMatter = (risk: RiskSettings, analysis: AnalysisSettings) =>
  risk.min_relative_confidence > 1 / analysis.waves.stored_per_timeframe + 1e-9
