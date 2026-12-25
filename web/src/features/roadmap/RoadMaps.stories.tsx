import { RoadMapDetails } from '@/features/roadmap/RoadMapDetails'
import { draftOf, draftProblems } from '@/features/roadmap/draft'
import { RoadMapsScreen } from '@/features/roadmap/RoadMapsScreen'
import { queryKeys } from '@/lib/queryKeys'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { roadMaps, seedRoadMaps } from '@/test/roadMapFixtures'
import { useRoadMapDraft } from '@/stores/roadMapDraft'
import preview from '../../../.storybook/preview'
import type { QueryClient } from '@tanstack/react-query'
import { ApiError } from '@/lib/api'

const reset = () => {
  resetStores()
  useRoadMapDraft.getState().close()
}

function Screen({ seed }: { seed: (client: QueryClient) => void }) {
  return (
    <Providers path="/road-maps" seed={seed}>
      <div className="h-dvh">
        <RoadMapsScreen />
      </div>
    </Providers>
  )
}

const listKey = [...queryKeys.roadMaps, 'list']

const meta = preview.meta({
  title: 'Road maps/Screen',
  component: RoadMapsScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: reset,
})

export const Default = meta.story({
  render: () => <Screen seed={(c) => seedRoadMaps(c, [roadMaps.reached])} />,
})

export const Empty = meta.story({
  render: () => <Screen seed={(c) => seedRoadMaps(c, [])} />,
})

export const Loading = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        void c.prefetchQuery({ queryKey: listKey, queryFn: () => new Promise<never>(() => {}) })
      }}
    />
  ),
})

export const Failed = meta.story({
  name: 'Error',
  render: () => (
    <Screen
      seed={(c) => {
        c.getQueryCache()
          .build(c, { queryKey: listKey })
          .setState({
            status: 'error',
            error: new ApiError(500, 'Something went wrong'),
            errorUpdateCount: 1,
            errorUpdatedAt: Date.now(),
            fetchStatus: 'idle',
          })
        c.setQueryDefaults(listKey, { retryOnMount: false })
      }}
    />
  ),
})

/** A new stage whose zone crosses the one before it. */
export const Form = meta.story({
  beforeEach: () => {
    reset()
    const draft = draftOf(roadMaps.waiting)
    draft.stages = draft.stages.slice(0, 2)
    draft.stages[1]!.low = '30000'
    useRoadMapDraft.getState().open({
      id: roadMaps.waiting.id,
      revision: 1,
      key: 'story',
      draft,
      problems: draftProblems(draft),
    })
  },
  render: () => <Screen seed={(c) => seedRoadMaps(c)} />,
})

export const Cancelled = meta.story({
  render: () => <Screen seed={(c) => seedRoadMaps(c, [roadMaps.cancelled])} />,
})

export const Details = meta.story({
  render: () => (
    <Providers seed={(c) => seedRoadMaps(c, [roadMaps.second])}>
      <div className="max-w-80 p-4">
        <RoadMapDetails id={String(roadMaps.second.id)} />
      </div>
    </Providers>
  ),
})
