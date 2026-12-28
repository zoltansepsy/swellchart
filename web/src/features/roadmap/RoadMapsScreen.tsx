import { Milestone, Plus } from 'lucide-react'
import { useEffect, useRef } from 'react'
import { useSearchParams } from 'react-router'

import { useLayout } from '@/app/layout'
import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { pickInstrument, useInstruments } from '@/features/instruments/instruments'
import { useRoadMaps } from '@/features/roadmap/api'
import { emptyDraft } from '@/features/roadmap/draft'
import { RoadMapCard } from '@/features/roadmap/RoadMapCard'
import { RoadMapForm } from '@/features/roadmap/RoadMapForm'
import { cn } from '@/lib/utils'
import { useRoadMapDraft } from '@/stores/roadMapDraft'
import { useUi } from '@/stores/ui'

/** `/road-maps?road_map=<id>` scrolls to that card and gives it the focus, once. */
function useCardLink(loaded: boolean) {
  const [params, setParams] = useSearchParams()
  const id = params.get('road_map')
  const cards = useRef(new Map<string, HTMLElement>())
  useEffect(() => {
    if (id === null || !loaded) return
    const card = cards.current.get(id)
    card?.scrollIntoView?.({ block: 'start' })
    card?.focus()
    setParams(
      (next) => {
        next.delete('road_map')
        return next
      },
      { replace: true },
    )
  }, [id, loaded, setParams])
  return (mapId: number) => (node: HTMLElement | null) => {
    if (node) cards.current.set(String(mapId), node)
    else cards.current.delete(String(mapId))
  }
}

/** The member's road maps: their own scenarios, followed on the chart. */
export function RoadMapsScreen() {
  const query = useRoadMaps({ refetchInterval: 60_000 })
  const form = useRoadMapDraft((s) => s.form)
  const open = useRoadMapDraft((s) => s.open)
  const instruments = useInstruments().data
  const current = useUi((s) => s.instrument)
  const inspectorOpen = useUi((s) => s.inspectorOpen)
  const phone = useLayout().mode === 'phone'
  const cardRef = useCardLink(query.data !== undefined)
  const data = query.data
  const instrument = instruments ? pickInstrument(current, instruments) : null
  const full = data !== undefined && data.road_maps.length >= data.defaults.max_road_maps

  const create = () => {
    if (!data || !instrument) return
    open({
      id: null,
      revision: 0,
      key: crypto.randomUUID(),
      draft: emptyDraft(instrument, data.defaults.reversal),
      problems: {},
    })
  }
  const newButton = (
    <Button size="sm" onClick={create} disabled={!data || !instrument || full}>
      <Plus aria-hidden />
      New road map
    </Button>
  )

  return (
    <div className="h-full overflow-y-auto">
      <div
        className={cn(
          'mx-auto flex max-w-3xl flex-col gap-4 p-4',
          inspectorOpen && !phone && 'xl:pr-84',
        )}
      >
        <header className="flex flex-col gap-2">
          <div className="flex items-center justify-between gap-2">
            <h1 className="text-xl font-semibold">Road maps</h1>
            {!form && newButton}
          </div>
          <p className="text-sm text-muted-foreground">
            Your own idea of the next months, followed on the chart. Not a trade signal.
          </p>
          {full && (
            <p className="text-sm text-muted-foreground">
              You keep {data.defaults.max_road_maps} road maps: delete one to add another.
            </p>
          )}
        </header>
        {form && data ? (
          <RoadMapForm
            // Another form starts clean: no alert or pending save of the one before.
            key={form.key}
            form={form}
            maps={data.road_maps}
            maxStages={data.defaults.max_stages}
            reload={async () => (await query.refetch()).data?.road_maps}
          />
        ) : null}
        <QueryStates
          query={query}
          label="road maps"
          skeleton={<ListSkeleton label="road maps" />}
          isEmpty={(list) => list.road_maps.length === 0}
          empty={
            form ? null : (
              <EmptyState icon={Milestone} title="You have no road map">
                Write down your own idea of the next months in two to five stages: each one a
                direction, a price area and, if you like, dates. The app watches the levels and
                tells you what happens. Press “New road map” to make one.
              </EmptyState>
            )
          }
        >
          {(list) => (
            <ul className="flex flex-col gap-4">
              {list.road_maps
                // The map being edited is in the form above.
                .filter((m) => m.id !== form?.id)
                .map((map) => (
                  <li key={map.id}>
                    <RoadMapCard map={map} ref={cardRef(map.id)} />
                  </li>
                ))}
            </ul>
          )}
        </QueryStates>
      </div>
    </div>
  )
}
