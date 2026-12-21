import type { UseQueryResult } from '@tanstack/react-query'
import type { ReactNode } from 'react'

import { ErrorState } from '@/components/ErrorState'
import { ListSkeleton } from '@/components/Skeletons'

interface QueryStatesProps<T> {
  query: Pick<
    UseQueryResult<T>,
    'data' | 'error' | 'isPending' | 'isError' | 'isFetching' | 'refetch'
  >
  /** Names the thing in the loading text, e.g. "watchlist". */
  label: string
  skeleton?: ReactNode
  /** Default: an empty array. */
  isEmpty?: (data: T) => boolean
  empty?: ReactNode
  compact?: boolean
  children: (data: T) => ReactNode
}

/**
 * Loading, error, empty and data for one query, so every screen handles all four (spec: UX
 * quality bar). A failed background refetch keeps showing the data it already has.
 */
export function QueryStates<T>({
  query,
  label,
  skeleton,
  isEmpty = (data) => Array.isArray(data) && data.length === 0,
  empty,
  compact,
  children,
}: QueryStatesProps<T>) {
  const { data } = query
  if (data !== undefined) return isEmpty(data) ? <>{empty}</> : <>{children(data)}</>
  if (query.isPending) return <>{skeleton ?? <ListSkeleton label={label} />}</>
  if (query.isError)
    return (
      <ErrorState
        error={query.error}
        compact={compact}
        retrying={query.isFetching}
        onRetry={() => void query.refetch()}
      />
    )
  return null
}
