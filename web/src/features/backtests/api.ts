import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
  type QueryKey,
} from '@tanstack/react-query'

import { errorMessage } from '@/features/settings/messages'
import { settingsKeys } from '@/features/settings/queries'
import { ApiError } from '@/lib/api'
import {
  cancelBacktest,
  estimateBacktest,
  getBacktest,
  getCurveTrades,
  isActive,
  listBacktests,
  startBacktest,
  type Backtest,
  type BacktestIn,
  type BacktestSummary,
  type RangeIn,
} from '@/lib/backtests'
import {
  applyFit,
  getCalibration,
  getCalibrationHistory,
  getFit,
  listFits,
  revertCalibration,
  startFit,
  type Fit,
} from '@/lib/calibration'
import { queryKeys } from '@/lib/queryKeys'
import { getAnalysisSettings } from '@/lib/settings'

export const backtestKeys = {
  list: [...queryKeys.backtests, 'list'] as const,
  run: (id: number) => [...queryKeys.backtests, 'run', id] as const,
  curve: (id: number) => [...queryKeys.backtests, 'curve', id] as const,
  estimate: (range: RangeIn) => [...queryKeys.backtests, 'estimate', range] as const,
}

export const calibrationKeys = {
  current: [...queryKeys.calibration, 'current'] as const,
  history: [...queryKeys.calibration, 'history'] as const,
  fits: [...queryKeys.calibration, 'fits', 'list'] as const,
  fit: (id: number) => [...queryKeys.calibration, 'fits', 'one', id] as const,
}

/** Live events move runs along; this covers a lost connection. */
const ACTIVE_POLL_MS = 60_000
const FIT_POLL_MS = 30_000

export const useBacktests = () =>
  useQuery({
    queryKey: backtestKeys.list,
    queryFn: async ({ signal }) => (await listBacktests(signal)).runs,
    refetchInterval: (q) =>
      q.state.data?.some((r) => isActive(r.status)) ? ACTIVE_POLL_MS : false,
  })

const is404 = (error: unknown) => error instanceof ApiError && error.status === 404

export function useBacktest(id: number | null) {
  const query = useQuery({
    queryKey: backtestKeys.run(id ?? 0),
    queryFn: ({ signal }) => getBacktest(id!, signal),
    enabled: id !== null,
    refetchInterval: (q) =>
      q.state.data && isActive(q.state.data.status) ? ACTIVE_POLL_MS : false,
  })
  const missing = id === null || is404(query.error)
  return { query, missing }
}

/** The closed trades of a finished run, which never change. */
export const useCurveTrades = (id: number, enabled: boolean) =>
  useQuery({
    queryKey: backtestKeys.curve(id),
    queryFn: ({ signal }) => getCurveTrades(id, signal),
    enabled,
    staleTime: Infinity,
    meta: { refetchOnRealtimeReconnect: false },
  })

export const useEstimate = (range: RangeIn | null) =>
  useQuery({
    queryKey: backtestKeys.estimate(range ?? { start: '' }),
    queryFn: ({ signal }) => estimateBacktest(range!, signal),
    enabled: range !== null,
    staleTime: 5 * 60_000,
    placeholderData: keepPreviousData,
    meta: { refetchOnRealtimeReconnect: false },
  })

export const useCalibration = (enabled = true) =>
  useQuery({
    queryKey: calibrationKeys.current,
    queryFn: ({ signal }) => getCalibration(signal),
    enabled,
  })

export const useCalibrationHistory = (enabled = true) =>
  useQuery({
    queryKey: calibrationKeys.history,
    queryFn: async ({ signal }) => (await getCalibrationHistory(signal)).changes,
    enabled,
  })

const pending = (fit: Fit) => fit.status === 'queued' || fit.status === 'running'

export const useFits = (enabled = true) =>
  useQuery({
    queryKey: calibrationKeys.fits,
    queryFn: async ({ signal }) => (await listFits(signal)).fits,
    enabled,
    refetchInterval: (q) => (q.state.data?.some(pending) ? FIT_POLL_MS : false),
  })

export function useFit(id: number | null) {
  const query = useQuery({
    queryKey: calibrationKeys.fit(id ?? 0),
    queryFn: ({ signal }) => getFit(id!, signal),
    enabled: id !== null,
    refetchInterval: (q) => (q.state.data && pending(q.state.data) ? FIT_POLL_MS : false),
  })
  return { query, missing: id === null || is404(query.error) }
}

/**
 * The guideline weights in force, read for a dialog opened at `since` (null: none is open). A cached
 * copy from before then is not trusted: `weights` stays undefined until a newer read arrives.
 */
export function useWeightsInForce(since: number | null) {
  const query = useQuery({
    queryKey: settingsKeys.analysis,
    queryFn: getAnalysisSettings,
    enabled: since !== null,
    staleTime: 0,
    refetchOnMount: 'always',
  })
  const fresh = since !== null && query.dataUpdatedAt >= since
  return {
    weights: fresh ? query.data?.waves.guideline_weights : undefined,
    failed: since !== null && !fresh && query.isError && !query.isFetching,
    retry: () => void query.refetch(),
  }
}

const RELOAD_WAIT_MS = 10_000

/**
 * A failed write may still have been stored (a lost answer): read again before the error is shown.
 */
async function reload(client: QueryClient, keys: QueryKey[]) {
  const all = Promise.all(keys.map((queryKey) => client.invalidateQueries({ queryKey })))
  await Promise.race([all, new Promise((done) => setTimeout(done, RELOAD_WAIT_MS))])
}

/** No answer, or a gateway's: the request may have been carried out. */
const maybeDone = (error: unknown) =>
  !(error instanceof ApiError) || [502, 503, 504].includes(error.status)

export type StartOutcome =
  | { kind: 'started'; id: number }
  /** A run was already queued or running. */
  | { kind: 'active'; id: number | null }
  | { kind: 'unknown' }
  | { kind: 'refused'; message: string }

async function readRuns(client: QueryClient): Promise<BacktestSummary[] | null> {
  const read = client.fetchQuery({
    queryKey: backtestKeys.list,
    queryFn: async () => (await listBacktests(AbortSignal.timeout(RELOAD_WAIT_MS))).runs,
    staleTime: 0,
    retry: false,
    networkMode: 'always',
  })
  return read.catch(() => null)
}

async function start(client: QueryClient, body: BacktestIn): Promise<StartOutcome> {
  let run: Backtest
  try {
    run = await startBacktest(body)
  } catch (error) {
    const runs = await readRuns(client)
    const active = runs?.find((r) => isActive(r.status)) ?? null
    if (error instanceof ApiError && error.status === 409) {
      return { kind: 'active', id: active?.id ?? null }
    }
    if (maybeDone(error)) {
      if (runs === null) return { kind: 'unknown' }
      if (active) return { kind: 'started', id: active.id }
    }
    if (error instanceof ApiError && error.status === 422 && Array.isArray(error.detail)) {
      return { kind: 'refused', message: 'Check the dates and the equity.' }
    }
    return { kind: 'refused', message: errorMessage(error) }
  }
  client.setQueryData(backtestKeys.run(run.id), run)
  void client.invalidateQueries({ queryKey: backtestKeys.list })
  return { kind: 'started', id: run.id }
}

// `networkMode: 'always'`: offline they fail at once, rather than wait and send later. Mutations
// are never retried. `start` never throws: what happened is in its outcome.
export function useStartBacktest() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: BacktestIn) => start(client, body),
    networkMode: 'always',
  })
}

export function useCancelBacktest() {
  const client = useQueryClient()
  const keys = (id: number) => [backtestKeys.list, backtestKeys.run(id)]
  return useMutation({
    mutationFn: (id: number) => cancelBacktest(id),
    networkMode: 'always',
    onSuccess: (_, id) => reload(client, keys(id)),
    onError: (_, id) => reload(client, keys(id)),
  })
}

export function useStartFit() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: startFit,
    networkMode: 'always',
    onSuccess: () => void client.invalidateQueries({ queryKey: calibrationKeys.fits }),
    onError: () => reload(client, [calibrationKeys.fits]),
  })
}

/** Applying or undoing changes the figures on counts and plans, and maybe the weights. */
function useCalibrationWrite<T>(write: (input: T) => Promise<unknown>) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: write,
    networkMode: 'always',
    onSuccess: () => {
      for (const queryKey of [
        queryKeys.calibration,
        queryKeys.scenarios,
        queryKeys.analysis,
        queryKeys.plans,
        queryKeys.settings,
      ]) {
        void client.invalidateQueries({ queryKey })
      }
    },
    onError: () => reload(client, [queryKeys.calibration]),
  })
}

export const useApplyFit = () =>
  useCalibrationWrite(
    ({ id, ...body }: { id: number; weights: boolean; expected_current: number | null }) =>
      applyFit(id, body),
  )

export const useRevert = () => useCalibrationWrite(revertCalibration)
