import { AlertTriangle } from 'lucide-react'

import { formatBarTime } from '@/features/chart/timeFormat'
import { conflictLabel, otherSide } from '@/features/mtf/conflicts'
import type { CellCounts } from '@/features/mtf/summary'
import { DIRECTION_ARROW } from '@/features/scenarios/format'
import type { Timeframe } from '@/lib/contract'

interface CellBadgesProps {
  tf: Timeframe
  main: boolean
  counts: CellCounts | null
  /** The replay time, when replaying: counts older than it are labelled. */
  replayTime: number | null
  onMakeMain?: () => void
}

/** The grid cell's legend row: main marker, next move, conflicts, and tree membership. */
export function CellBadges({ tf, main, counts, replayTime, onMakeMain }: CellBadgesProps) {
  const countsAt = counts?.asOf ? Date.parse(counts.asOf) / 1000 : null
  const stale = replayTime !== null && countsAt !== null && countsAt < replayTime
  const partners = counts ? [...new Set(counts.conflicts.map((c) => otherSide(c, tf)))] : []
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      {main ? (
        <span className="rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ring-ring">Main</span>
      ) : (
        <button
          type="button"
          aria-label={`Make ${tf} the main timeframe`}
          onClick={onMakeMain}
          className="h-6 rounded-md border px-2 text-xs text-muted-foreground transition-colors hover:bg-accent/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          Make main
        </button>
      )}
      {counts && counts.nextMove && (
        <span className="inline-flex items-center gap-1 text-xs">
          Next
          <span aria-hidden>{DIRECTION_ARROW[counts.nextMove]}</span>
          {counts.nextMove}
        </span>
      )}
      {partners.length > 0 && counts && (
        <span
          className="inline-flex items-center gap-1 text-xs"
          aria-label={counts.conflicts.map((c) => conflictLabel(c, tf)).join('. ')}
        >
          <AlertTriangle className="size-3 text-warning" aria-hidden />
          <span aria-hidden>vs {partners.join(', ')}</span>
        </span>
      )}
      {counts && !counts.inTree && (
        <span className="text-xs text-muted-foreground">Not in this tree</span>
      )}
      {counts === null && <span className="text-xs text-muted-foreground">Not analysed</span>}
      {stale && countsAt !== null && (
        <span className="text-xs text-muted-foreground">
          Counts as of {formatBarTime(countsAt, tf, 'UTC')}
          {tf === '1d' || tf === '1w' ? '' : ' UTC'}
        </span>
      )}
    </div>
  )
}
