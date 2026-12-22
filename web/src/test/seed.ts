import type { QueryClient, QueryKey } from '@tanstack/react-query'

/** A query that never finishes: its screen shows the loading state. */
export function seedPending(client: QueryClient, queryKey: QueryKey) {
  client.removeQueries({ queryKey, exact: true })
  void client.prefetchQuery({ queryKey, queryFn: () => new Promise<never>(() => {}) })
}

/** A query that has failed: its screen shows the error state, without retrying. */
export function seedError(client: QueryClient, queryKey: QueryKey, error: unknown) {
  client.removeQueries({ queryKey, exact: true })
  client
    .getQueryCache()
    .build(client, { queryKey })
    .setState({
      status: 'error',
      error: error as Error,
      errorUpdateCount: 1,
      errorUpdatedAt: Date.now(),
      fetchStatus: 'idle',
    })
  client.setQueryDefaults(queryKey, { retryOnMount: false })
}
