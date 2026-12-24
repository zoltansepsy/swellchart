/** Why the Open list is empty, from what is already served. Pure. */
import type { AnalysisSummary } from '@/lib/analysis'
import type { AnalysisSettings, RiskSettings } from '@/lib/settings'

export type WhyNoPlans =
  | { kind: 'unknown' }
  | { kind: 'not_following' }
  | { kind: 'likelihood'; minimum: number; best: number }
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
  summary: AnalysisSummary | null
}): WhyNoPlans {
  if (!risk || !analysis || !followed) return { kind: 'unknown' }
  if (!followsPlanMarket(analysis, followed)) return { kind: 'not_following' }
  const minimum = risk.min_relative_confidence
  const shares = (summary?.timeframes ?? []).flatMap((t) =>
    t.scenarios.map((s) => s.relative_confidence),
  )
  if (shares.length > 0) {
    const best = Math.max(...shares)
    if (best < minimum - 1e-9) return { kind: 'likelihood', minimum, best }
  }
  return {
    kind: 'waiting',
    minimum,
    rewardToRisk: risk.min_reward_to_risk,
    opposing: risk.propose_counter_trend ? null : risk.max_opposing_confidence,
  }
}

/** Plans are made for members who follow the wave series or the perpetual. */
export const followsPlanMarket = (analysis: AnalysisSettings, followed: readonly string[]) =>
  followed.includes(analysis.data.wave_series_btc) ||
  followed.includes(analysis.data.plan_instrument)
