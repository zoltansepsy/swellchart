import { useMutation, useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query'

import { ApiError } from '@/lib/api'
import {
  getAnalysisDefaults,
  getAnalysisSettings,
  getUserDefaults,
  getUserSettings,
  putAnalysisSettings,
  putInterfaceSettings,
  putUserSettings,
  type SettingsChange,
} from '@/lib/settings'
import { accountKeys } from '@/features/account/queries'
import {
  inviteMember,
  listMembers,
  removeMember,
  resetSignIn,
  type InviteRequest,
} from '@/lib/members'
import { queryKeys } from '@/lib/queryKeys'
import { getAllInstruments, getWatchlist, putWatchlist, setWatched } from '@/lib/watchlist'

export const settingsKeys = {
  mine: [...queryKeys.settings, 'mine'],
  mineDefaults: [...queryKeys.settings, 'mine', 'defaults'],
  analysis: [...queryKeys.settings, 'analysis'],
  analysisDefaults: [...queryKeys.settings, 'analysis', 'defaults'],
  /** Every instrument, watched or not (admin). Under `instruments`, so health events refresh it. */
  allInstruments: [...queryKeys.instruments, 'all'],
} as const

export const useUserSettings = () =>
  useQuery({ queryKey: settingsKeys.mine, queryFn: getUserSettings, staleTime: 60_000 })

export const useUserDefaults = () =>
  useQuery({ queryKey: settingsKeys.mineDefaults, queryFn: getUserDefaults, staleTime: Infinity })

/** Both saves of the personal settings run one after another: each answer replaces the cache. */
const PERSONAL_SAVES = { id: 'personal-settings' }

export function useSaveUserSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (change: SettingsChange) => putUserSettings(change),
    scope: PERSONAL_SAVES,
    onSuccess: (data, change) => {
      client.setQueryData(settingsKeys.mine, data)
      // Display settings change what is drawn, not what plans or the account hold.
      if (Object.keys(change).join() === 'display') return
      // Equity and the portfolio limit are read with the plans.
      void client.invalidateQueries({ queryKey: queryKeys.plans })
      // GET /account says which equity and fee are in force.
      void client.invalidateQueries({ queryKey: accountKeys.status })
    },
  })
}

/**
 * The view and what was seen (#132), outside the settings form. Data is null when the server did
 * not store it.
 */
export function useSaveInterfaceSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: putInterfaceSettings,
    scope: PERSONAL_SAVES,
    onSuccess: (data) => {
      if (data) client.setQueryData(settingsKeys.mine, data)
    },
  })
}

export const useAnalysisSettings = () =>
  useQuery({ queryKey: settingsKeys.analysis, queryFn: getAnalysisSettings, staleTime: 60_000 })

export const useAnalysisDefaults = () =>
  useQuery({
    queryKey: settingsKeys.analysisDefaults,
    queryFn: getAnalysisDefaults,
    staleTime: Infinity,
  })

export function useSaveAnalysisSettings() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (change: SettingsChange) => putAnalysisSettings(change),
    onSuccess: (data) => {
      client.setQueryData(settingsKeys.analysis, data)
      // `required_by` follows data.wave_series_btc and data.plan_instrument.
      void client.invalidateQueries({ queryKey: settingsKeys.allInstruments })
      // The source of the long/short ratio and where the words begin.
      void client.invalidateQueries({ queryKey: queryKeys.marketContext })
    },
  })
}

export const useWatchlist = () =>
  useQuery({ queryKey: queryKeys.watchlist, queryFn: getWatchlist, staleTime: 60_000 })

export function useSetWatchlist() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (keys: string[]) => putWatchlist(keys),
    onSuccess: (data) => client.setQueryData(queryKeys.watchlist, data),
    // The list was stale: an admin unwatched something since it loaded.
    onError: (error) => {
      if (error instanceof ApiError && error.status === 422) {
        void client.invalidateQueries({ queryKey: queryKeys.instruments })
        void client.invalidateQueries({ queryKey: queryKeys.watchlist })
      }
    },
  })
}

export const useAllInstruments = () =>
  useQuery({ queryKey: settingsKeys.allInstruments, queryFn: getAllInstruments, staleTime: 60_000 })

export function useSetWatched() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ key, watched }: { key: string; watched: boolean }) => setWatched(key, watched),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: queryKeys.instruments })
      void client.invalidateQueries({ queryKey: queryKeys.watchlist })
    },
  })
}

export const useMembers = () =>
  useQuery({ queryKey: queryKeys.members, queryFn: listMembers, staleTime: 30_000 })

// The one-time passwords live in these mutations' results: gcTime 0 drops them when unmounted.
export function useInvite() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: InviteRequest) => inviteMember(body),
    gcTime: 0,
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.members }),
  })
}

export function useResetSignIn() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) => resetSignIn(userId),
    gcTime: 0,
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.members }),
  })
}

export function useRemoveMember() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (userId: string) => removeMember(userId),
    gcTime: 0,
    onSuccess: () => void client.invalidateQueries({ queryKey: queryKeys.members }),
  })
}

type Pair<A, B> = [A, B]

/** Two queries as one, for `QueryStates`: data once both have it; pending or failed if either is. */
export function combineQueries<A, B>(
  a: UseQueryResult<A>,
  b: UseQueryResult<B>,
): Pick<
  UseQueryResult<Pair<A, B>>,
  'data' | 'error' | 'isPending' | 'isError' | 'isFetching' | 'refetch'
> {
  const data =
    a.data !== undefined && b.data !== undefined ? ([a.data, b.data] as Pair<A, B>) : undefined
  return {
    data,
    error: a.error ?? b.error,
    isError: data === undefined && (a.isError || b.isError),
    isPending: data === undefined && !(a.isError || b.isError),
    isFetching: a.isFetching || b.isFetching,
    refetch: (async () => {
      await Promise.all([a.refetch(), b.refetch()])
      return undefined as never
    }) as UseQueryResult<Pair<A, B>>['refetch'],
  } as ReturnType<typeof combineQueries<A, B>>
}
