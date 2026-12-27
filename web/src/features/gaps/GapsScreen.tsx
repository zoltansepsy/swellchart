import { lazy, Suspense } from 'react'
import { useSearchParams } from 'react-router'

import { useAlertLink } from '@/app/useAlertLink'
import { CardSkeleton } from '@/components/Skeletons'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { useGap } from '@/features/gaps/api'
import { GapLedger } from '@/features/gaps/ledger/GapLedger'
import { chartTargetFor } from '@/features/gaps/showOnChart'
import { useUi } from '@/stores/ui'

const LazyGapStatsTab = lazy(() =>
  import('@/features/gaps/stats/GapStatsTab').then((m) => ({ default: m.GapStatsTab })),
)

/** `/gaps?gap=<id>` (alert links): that gap's market and timeframe, and its details. */
function useGapLink() {
  const [params] = useSearchParams()
  const lookup = useGap(params.get('gap') || null)
  useAlertLink(
    'gap',
    (id, instruments) => {
      const ui = useUi.getState()
      const gap = lookup.gap
      if (gap) {
        const target = chartTargetFor(gap, undefined, instruments)
        if (instruments.some((i) => i.key === target.instrument)) {
          ui.setInstrument(target.instrument)
        }
        if (target.timeframe) ui.setTimeframe(target.timeframe)
        useUi.setState(gap.kind === 'fvg' ? { showFvgs: true } : { showGaps: true })
      }
      // Also when it is gone: the details say so.
      ui.select({ kind: 'gap', id })
    },
    !params.get('gap') || lookup.status !== 'pending',
  )
}

/** The gap ledger and its fill statistics (spec: UI › Screens › Gap ledger). */
export function GapsScreen() {
  const [params, setParams] = useSearchParams()
  useGapLink()
  const tab = params.get('tab') === 'stats' ? 'stats' : 'ledger'
  const onTab = (value: string) => {
    setParams(value === 'stats' ? { tab: 'stats' } : {}, { replace: true })
  }
  return (
    <Tabs value={tab} onValueChange={onTab} className="h-full gap-0">
      <div className="px-4 pt-4">
        <h1 className="mb-3 text-xl font-semibold">Gaps</h1>
        <TabsList variant="line">
          <TabsTrigger value="ledger">Open gaps</TabsTrigger>
          <TabsTrigger value="stats">How often they fill</TabsTrigger>
        </TabsList>
      </div>
      <TabsContent value="ledger" className="min-h-0 flex-1 overflow-auto">
        <GapLedger variant="screen" />
      </TabsContent>
      <TabsContent value="stats" className="min-h-0 flex-1 overflow-auto">
        <Suspense fallback={<CardSkeleton label="statistics" />}>
          <LazyGapStatsTab />
        </Suspense>
      </TabsContent>
    </Tabs>
  )
}
