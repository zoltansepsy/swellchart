import { keepPreviousData, useInfiniteQuery, useQuery } from '@tanstack/react-query'

import { fetchMoves } from '@/lib/moves'
import { queryKeys } from '@/lib/queryKeys'

/** More than a day is likely to bring, so that today's count is whole. */
export const MOVES_LIMIT = 50

export const movesKey = [...queryKeys.news, 'moves'] as const

/** Sudden moves, newest first. No live event announces them: asked again every minute. */
export function useMoves() {
  return useInfiniteQuery({
    queryKey: movesKey,
    queryFn: ({ pageParam, signal }) =>
      fetchMoves({ limit: MOVES_LIMIT, before: pageParam }, signal),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => (page.more ? page.moves.at(-1)?.id : undefined),
    staleTime: 30_000,
    refetchInterval: (query) => 60_000 * Math.max(1, query.state.data?.pages.length ?? 1),
    refetchOnWindowFocus: true,
  })
}

export const moveKey = (id: number) => [...movesKey, id] as const

/** One move by its id, for a link to one that is not loaded; null when it is gone. */
export function useMove(id: number, enabled: boolean) {
  return useQuery({
    queryKey: moveKey(id),
    queryFn: async ({ signal }) => {
      const page = await fetchMoves({ limit: 1, before: id + 1 }, signal)
      return page.moves[0]?.id === id ? page.moves[0] : null
    },
    enabled,
    staleTime: 60_000,
  })
}

/** The most one request gives. */
export const SPAN_LIMIT = 100

/** The times a chart shows, as ISO strings; no `until` while it reaches the newest candle. */
export interface Span {
  since: string
  until?: string
}

export const spanKey = (span: Span | null) =>
  [...movesKey, 'span', span?.since ?? null, span?.until ?? null] as const

/** The moves of the span a chart shows, asked again every minute. */
export function useSpanMoves(span: Span | null) {
  return useQuery({
    queryKey: spanKey(span),
    queryFn: ({ signal }) => fetchMoves({ limit: SPAN_LIMIT, ...span! }, signal),
    enabled: span !== null,
    // The marks stay while a move of the chart asks for another span.
    placeholderData: keepPreviousData,
    staleTime: 30_000,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  })
}
