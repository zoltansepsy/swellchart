import type { ReactNode } from 'react'

import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'

function Loading({
  label,
  className,
  children,
}: {
  label: string
  className?: string
  children: ReactNode
}) {
  return (
    <div role="status" aria-label={`Loading ${label}`} aria-busy="true" className={className}>
      {children}
    </div>
  )
}

/** Rows of two bars, for lists such as the watchlist. */
export function ListSkeleton({ rows = 5, label = 'list' }: { rows?: number; label?: string }) {
  return (
    <Loading label={label} className="flex flex-col gap-3 p-3">
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} className="flex flex-col gap-1.5">
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-3 w-1/3" />
        </div>
      ))}
    </Loading>
  )
}

export function TableSkeleton({
  rows = 6,
  columns = 5,
  label = 'table',
}: {
  rows?: number
  columns?: number
  label?: string
}) {
  return (
    <Loading label={label} className="flex flex-col gap-2 p-3">
      {Array.from({ length: rows }, (_, r) => (
        <div key={r} className="flex gap-3">
          {Array.from({ length: columns }, (_, c) => (
            <Skeleton key={c} className="h-4 flex-1" />
          ))}
        </div>
      ))}
    </Loading>
  )
}

export function CardSkeleton({ label = 'details' }: { label?: string }) {
  return (
    <Loading label={label} className="flex flex-col gap-3 rounded-lg border bg-card p-4">
      <Skeleton className="h-5 w-1/2" />
      <Skeleton className="h-4 w-full" />
      <Skeleton className="h-4 w-5/6" />
      <Skeleton className="h-4 w-2/3" />
    </Loading>
  )
}

/** Fixed bar heights (percent), so screenshots are identical on every run. */
const BAR_HEIGHTS = [
  38, 52, 47, 61, 58, 70, 64, 55, 49, 57, 66, 72, 68, 60, 63, 75, 81, 77, 70, 74, 83, 79, 86, 90,
]

/** Fills its parent with pale candle-like bars and a price axis. */
export function ChartSkeleton({
  label = 'chart',
  className,
}: {
  label?: string
  className?: string
}) {
  return (
    <Loading label={label} className={cn('flex size-full min-h-48', className)}>
      <div className="flex flex-1 items-end gap-1 p-3">
        {BAR_HEIGHTS.map((h, i) => (
          <div
            key={i}
            className="flex-1 animate-pulse rounded-sm bg-muted"
            style={{ height: `${h}%` }}
          />
        ))}
      </div>
      <div className="flex w-14 flex-col justify-between border-l p-2">
        {Array.from({ length: 5 }, (_, i) => (
          <Skeleton key={i} className="h-3 w-full" />
        ))}
      </div>
    </Loading>
  )
}
