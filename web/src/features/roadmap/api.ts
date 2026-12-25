import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

import { renumbered, type FormDraft } from '@/features/roadmap/draft'
import { ApiError } from '@/lib/api'
import { queryKeys } from '@/lib/queryKeys'
import {
  createRoadMap,
  deleteRoadMap,
  fetchRoadMaps,
  setRoadMapStage,
  updateRoadMap,
  type RoadMap,
  type RoadMapEdit,
  type RoadMapIn,
  type RoadMapList,
} from '@/lib/roadMaps'
import { useRoadMapDraft } from '@/stores/roadMapDraft'

// Imports no chart code: the inspector and the sheet load this file.

const listKey = [...queryKeys.roadMaps, 'list'] as const

/** Every road map of the member, on all instruments: one query. Events refresh it. */
export function useRoadMaps({
  refetchInterval = 300_000,
  enabled = true,
}: { refetchInterval?: number; enabled?: boolean } = {}) {
  return useQuery({
    queryKey: listKey,
    queryFn: ({ signal }) => fetchRoadMaps(signal),
    staleTime: 30_000,
    refetchInterval,
    enabled,
  })
}

/** Writes the server's answer into the list (`map` null: it is gone), then reads it again. */
function store(client: QueryClient, id: number, map: RoadMap | null) {
  client.setQueryData<RoadMapList>(listKey, (list) => {
    if (!list) return list
    const others = list.road_maps.filter((m) => m.id !== id)
    const road_maps = map ? [...others, map].sort((a, b) => b.id - a.id) : others
    return { ...list, road_maps }
  })
  void client.invalidateQueries({ queryKey: queryKeys.roadMaps })
}

export type SaveRoadMap = ({ id: null; body: RoadMapIn } | { id: number; body: RoadMapEdit }) & {
  /** The form it was sent from; a new road map's create key is the form's. */
  sent: { key: string; draft: FormDraft }
}

/** The form's key already stored a road map with other content: its id. */
function storedUnderKey(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null
  const detail = error.detail as { code?: unknown; id?: unknown } | null
  return detail?.code === 'key' && typeof detail.id === 'number' ? detail.id : null
}

// The two below run for the mutation itself, so also when the form's screen has gone meanwhile
// (a turned phone). Both leave another form alone.

/** A stored road map keeps its instrument: another one in the form is dropped, and said so. */
const instrumentNotice = (draft: FormDraft, map: RoadMap) =>
  draft.instrument === map.instrument ? undefined : { instrument: map.instrument }

/** Done with the form, unless it was changed while saving: then it now edits what was saved. */
function afterSave({ sent }: SaveRoadMap, map: RoadMap) {
  const { form, change, close } = useRoadMapDraft.getState()
  if (form?.key !== sent.key) return
  if (form.draft === sent.draft) return close()
  change({
    id: map.id,
    revision: map.revision,
    draft: renumbered({ ...form.draft, instrument: map.instrument }, sent.draft.stages),
    base: sent.draft,
    notice: instrumentNotice(form.draft, map),
  })
}

/** The form becomes an edit of the stored map, keeping what was typed. */
function editStored({ sent }: SaveRoadMap, map: RoadMap) {
  const { form, change } = useRoadMapDraft.getState()
  if (form?.key !== sent.key) return
  // What was stored is not known here: stages are taken to have kept their places.
  const places = form.draft.stages.slice(0, map.stages.length)
  change({
    id: map.id,
    // What a create stores: an edit made elsewhere since is then reported, not written over.
    revision: 1,
    draft: renumbered({ ...form.draft, instrument: map.instrument }, places),
    notice: instrumentNotice(form.draft, map),
  })
}

// `networkMode: 'always'`: offline they fail at once, rather than wait and send later.
export function useSaveRoadMap() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (save: SaveRoadMap) =>
      save.id === null
        ? createRoadMap(save.body, save.sent.key)
        : updateRoadMap(save.id, save.body),
    networkMode: 'always',
    onSuccess: (map, save) => {
      store(client, map.id, map)
      afterSave(save, map)
    },
    onError: async (error, save) => {
      const id = storedUnderKey(error)
      if (id === null) return
      try {
        const list = await client.fetchQuery({
          queryKey: listKey,
          queryFn: ({ signal }) => fetchRoadMaps(signal),
          staleTime: 0,
          // Fail rather than wait: the form is locked until this ends.
          networkMode: 'always',
          retry: false,
        })
        const map = list.road_maps.find((m) => m.id === id)
        if (map) editStored(save, map)
      } catch {
        const { form, change } = useRoadMapDraft.getState()
        // Saving again is answered the same way, and reads the list again.
        if (form?.key === save.sent.key) change({ notice: 'unread' })
      }
    },
  })
}

export function useSetRoadMapStage() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, stage }: { id: number; stage: number }) => setRoadMapStage(id, stage),
    networkMode: 'always',
    onSuccess: (map) => store(client, map.id, map),
    onError: () => client.invalidateQueries({ queryKey: queryKeys.roadMaps }),
  })
}

export function useDeleteRoadMap() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => deleteRoadMap(id),
    networkMode: 'always',
    onSuccess: (_, id) => store(client, id, null),
    onError: () => client.invalidateQueries({ queryKey: queryKeys.roadMaps }),
  })
}
