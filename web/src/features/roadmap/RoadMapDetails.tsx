import { Milestone } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { CardSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { useRoadMaps } from '@/features/roadmap/api'
import { RoadMapCard } from '@/features/roadmap/RoadMapCard'
import { useUi } from '@/stores/ui'

/** The selected road map in the inspector, the side panel and the phone sheet. */
export function RoadMapDetails({ id }: { id: string }) {
  const query = useRoadMaps()
  const map = query.data?.road_maps.find((m) => String(m.id) === id)
  if (map) return <RoadMapCard key={map.id} map={map} />
  if (query.data) {
    return (
      <EmptyState
        compact
        icon={Milestone}
        title="This road map was not found"
        action={
          <Button variant="outline" size="sm" onClick={() => useUi.getState().clearSelection()}>
            Clear selection
          </Button>
        }
      >
        None of your road maps has this id.
      </EmptyState>
    )
  }
  if (query.isError) {
    return <ErrorState compact error={query.error} onRetry={() => void query.refetch()} />
  }
  return <CardSkeleton label="road map" />
}
