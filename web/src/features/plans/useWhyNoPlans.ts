import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import { followsPlanMarket, whyNoPlans, type WhyNoPlans } from '@/features/plans/why'
import { useAnalysisSettings, useUserSettings, useWatchlist } from '@/features/settings/queries'

export function useWhyNoPlans(): WhyNoPlans {
  const risk = useUserSettings().data?.risk
  const analysis = useAnalysisSettings().data
  const followed = useWatchlist().data?.instruments
  const enabled = !!analysis && !!followed && followsPlanMarket(analysis, followed)
  const query = useAnalysisSummary(analysis?.data.wave_series_btc ?? null, {
    asOf: null,
    focus: null,
    focusTf: null,
    enabled,
  })
  const summary = usableAt(query.data, null)
  // Without the counts nothing can be said about the likelihood.
  if (enabled && !summary) return { kind: 'unknown' }
  return whyNoPlans({ risk, analysis, followed, summary })
}
