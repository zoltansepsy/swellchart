import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { queryKeys } from '@/lib/queryKeys'
import {
  createLinkCode,
  getRecentAlerts,
  getTelegram,
  sendTestAlert,
  unlinkTelegram,
  type TelegramStatus,
} from '@/lib/telegram'

// Under `alerts`, so an alert event (a link change, a delivery) refreshes them.
export const telegramKeys = {
  status: [...queryKeys.alerts, 'telegram'],
  recent: [...queryKeys.alerts, 'recent'],
} as const

/** `waiting`: a link code is shown, so poll until the chat appears. */
export const useTelegram = (waiting = false) =>
  useQuery({
    queryKey: telegramKeys.status,
    queryFn: getTelegram,
    staleTime: 30_000,
    refetchInterval: waiting ? 3_000 : false,
  })

export const useRecentAlerts = () =>
  useQuery({
    queryKey: telegramKeys.recent,
    queryFn: () => getRecentAlerts(20),
    staleTime: 30_000,
  })

// The code lives only in this mutation's result: gcTime 0 drops it when unmounted.
export const useLinkCode = () => useMutation({ mutationFn: createLinkCode, gcTime: 0 })

export function useUnlinkTelegram() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: unlinkTelegram,
    onSuccess: () => {
      client.setQueryData<TelegramStatus>(telegramKeys.status, (old) =>
        old ? { ...old, link: null } : old,
      )
      void client.invalidateQueries({ queryKey: telegramKeys.recent })
    },
  })
}

export function useSendTestAlert() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: sendTestAlert,
    gcTime: 0,
    onSuccess: () => void client.invalidateQueries({ queryKey: telegramKeys.recent }),
  })
}
