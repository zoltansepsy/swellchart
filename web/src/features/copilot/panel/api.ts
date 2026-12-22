import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { ApiError } from '@/lib/api'
import {
  deleteConversation,
  fetchConversation,
  fetchConversations,
  fetchUsage,
  type Conversation,
} from '@/lib/copilot'
import { queryKeys } from '@/lib/queryKeys'
import { useCopilot } from '@/stores/copilot'

export const copilotKeys = {
  list: [...queryKeys.copilot, 'list'] as const,
  usage: [...queryKeys.copilot, 'usage'] as const,
  conversation: (id: number) => [...queryKeys.copilot, 'conversation', id] as const,
}

const PAGE = 50

export function useConversations(enabled = true) {
  return useQuery({
    enabled,
    queryKey: copilotKeys.list,
    queryFn: ({ signal }) => fetchConversations(200, signal),
    staleTime: 30_000,
  })
}

/** Newest page first: page 0 holds the latest messages, later pages older ones. */
export function useConversation(id: number | null) {
  return useInfiniteQuery({
    queryKey: copilotKeys.conversation(id ?? 0),
    queryFn: ({ pageParam, signal }) =>
      fetchConversation(id!, { limit: PAGE, before: pageParam ?? undefined }, signal),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => (page.has_more ? page.messages[0]?.id : undefined),
    enabled: id !== null,
    staleTime: 60_000,
  })
}

export function useUsage() {
  return useQuery({
    queryKey: copilotKeys.usage,
    queryFn: ({ signal }) => fetchUsage(signal),
    staleTime: 60_000,
    // At the cap, notice the reset without a reload.
    refetchInterval: (query) => (query.state.data?.remaining === 0 ? 60_000 : false),
  })
}

export function useDeleteConversation() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (id: number) => {
      try {
        await deleteConversation(id)
      } catch (error) {
        // Already gone is what was asked for.
        if (!(error instanceof ApiError && error.status === 404)) throw error
      }
    },
    onSuccess: async (_, id) => {
      await client.cancelQueries({ queryKey: copilotKeys.list })
      client.setQueryData<Conversation[]>(copilotKeys.list, (list) =>
        list?.filter((c) => c.id !== id),
      )
      client.removeQueries({ queryKey: copilotKeys.conversation(id) })
      useCopilot.getState().forget(String(id))
    },
  })
}
