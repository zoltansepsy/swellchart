import { lazy, Suspense } from 'react'
import { useSearchParams } from 'react-router'

import { CardSkeleton } from '@/components/Skeletons'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { GapLedger } from '@/features/gaps/ledger/GapLedger'

const LazyGapStatsTab = lazy(() =>
  import('@/features/gaps/stats/GapStatsTab').then((m) => ({ default: m.GapStatsTab })),
)

/** The gap ledger and its fill statistics (spec: UI › Screens › Gap ledger). */
export function GapsScreen() {
  const [params, setParams] = useSearchParams()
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
