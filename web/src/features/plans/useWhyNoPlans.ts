import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import { countsMatter, followsPlanMarket, whyNoPlans, type WhyNoPlans } from '@/features/plans/why'
import { useAnalysisSettings, useUserSettings, useWatchlist } from '@/features/settings/queries'

export function useWhyNoPlans(): WhyNoPlans {
  const settings = useUserSettings()
  const analysisQuery = useAnalysisSettings()
  const watchlist = useWatchlist()
  const risk = settings.data?.risk
  const analysis = analysisQuery.data
  const followed = watchlist.data?.instruments
  const enabled =
    !!risk &&
    !!analysis &&
    !!followed &&
    followsPlanMarket(analysis, followed) &&
    countsMatter(risk, analysis)
  const counts = useAnalysisSummary(analysis?.data.wave_series_btc ?? null, {
    asOf: null,
    focus: null,
    focusTf: null,
    enabled,
  })
  // A text or a button that changes under the pointer is worse than one that comes a moment later.
  if (settings.isPending || analysisQuery.isPending || watchlist.isPending) {
    return { kind: 'loading' }
  }
  return whyNoPlans({ risk, analysis, followed, summary: usableAt(counts.data, null) })
}
