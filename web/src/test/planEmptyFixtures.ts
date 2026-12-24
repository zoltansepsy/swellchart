/** What the empty Open view reads, for its stories and tests. */
import type { QueryClient } from '@tanstack/react-query'

import { summaryKeys, type SummaryResult } from '@/features/mtf/summary'
import { settingsKeys } from '@/features/settings/queries'
import type { AnalysisSummary } from '@/lib/analysis'
import type { RiskSettings } from '@/lib/settings'
import { queryKeys } from '@/lib/queryKeys'
import { mtfSummary } from '@/test/mtfFixtures'
import { analysisDefaults, userDefaults } from '@/test/settingsFixtures'

const SERIES = analysisDefaults.data.wave_series_btc

/** The summary with `best` as the highest likelihood of any count. */
export function summaryWithBest(best: number): AnalysisSummary {
  const summary = mtfSummary({ instrument: SERIES })
  return {
    ...summary,
    timeframes: summary.timeframes.map((t) => ({
      ...t,
      scenarios: t.scenarios.map((s, i) => ({
        ...s,
        relative_confidence: i === 0 ? best : best / 2,
      })),
    })),
  }
}

export function seedWhyNoPlans(
  client: QueryClient,
  {
    risk = {},
    followed = [SERIES],
    best = 0.084,
  }: { risk?: Partial<RiskSettings>; followed?: string[]; best?: number } = {},
) {
  client.setQueryData(settingsKeys.mine, {
    ...userDefaults,
    risk: { ...userDefaults.risk, ...risk },
  })
  client.setQueryData(settingsKeys.analysis, analysisDefaults)
  client.setQueryData(queryKeys.watchlist, { instruments: followed })
  const result: SummaryResult = { asOf: null, summary: summaryWithBest(best) }
  client.setQueryData(summaryKeys.live(SERIES, null, null), result)
}
