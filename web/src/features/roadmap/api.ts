import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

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

export type SaveRoadMap =
  { id: null; body: RoadMapIn; key: string } | { id: number; body: RoadMapEdit }

// `networkMode: 'always'`: offline they fail at once, rather than wait and send later.
export function useSaveRoadMap() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (save: SaveRoadMap) =>
      save.id === null ? createRoadMap(save.body, save.key) : updateRoadMap(save.id, save.body),
    networkMode: 'always',
    onSuccess: (map) => store(client, map.id, map),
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
