/**
 * A grid chart's own head, above its candles: the candle length, what its counts say, and a place
 * for the reading, which the chart below fills.
 */
import type { ComponentProps, Ref } from 'react'

import { Button } from '@/components/ui/button'
import { streamStatusLabel } from '@/features/chart/readout'
import { CANDLE_LENGTHS } from '@/features/help/terms'
import { CellBadges } from '@/features/mtf/CellBadges'
import type { LiveStatus } from '@/features/prices/useLiveCandles'

export function CellHead({
  reading,
  older,
  onRetryOlder,
  stream,
  ...badges
}: ComponentProps<typeof CellBadges> & {
  reading: Ref<HTMLDivElement>
  older: string | null
  onRetryOlder?: () => void
  /** This chart's own price stream. */
  stream: LiveStatus
}) {
  const off = stream === 'reconnecting' || stream === 'connecting' || stream === 'paused'
  return (
    <div className="flex shrink-0 flex-col gap-0.5 border-b px-2 py-1">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-xs font-medium">{CANDLE_LENGTHS[badges.tf]} candles</span>
        <CellBadges {...badges} />
        {off && (
          <span className="text-xs text-warning">
            {streamStatusLabel({ stream, feedStale: false })}
          </span>
        )}
        {older && (
          <span role="status" className="flex items-center gap-2 text-xs text-muted-foreground">
            {older}
            {onRetryOlder && (
              <Button size="xs" variant="outline" onClick={onRetryOlder}>
                Try again
              </Button>
            )}
          </span>
        )}
      </div>
      <div ref={reading} className="min-h-8" />
    </div>
  )
}
