import { History, LayoutGrid } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { isBitcoin } from '@/features/instruments/instruments'
import { ConflictBanner } from '@/features/mtf/ConflictBanner'
import type { AnalysisSummary } from '@/lib/analysis'
import { useUi } from '@/stores/ui'

interface GridHeaderProps {
  summary: AnalysisSummary | null
  status: 'pending' | 'error' | 'success'
  /** Wave counts are shown: when off the banner says so and nothing is requested. */
  showScenarios: boolean
  onRetry: () => void
  onShow: (scenarioId: string) => void
  focusNote: string | null
  replayActive: boolean
  onReplay: () => void
  onSingle: () => void
}

/** The grid's one 40 px row: conflicts in words, then Replay and "1 chart". */
export function GridHeader({
  summary,
  status,
  showScenarios,
  onRetry,
  onShow,
  focusNote,
  replayActive,
  onReplay,
  onSingle,
}: GridHeaderProps) {
  const instrument = useUi((s) => s.instrument)
  let banner
  if (!showScenarios) {
    banner = (
      <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
        Wave counts are off.
      </p>
    )
  } else if (summary) {
    banner = (
      <ConflictBanner
        conflicts={summary.conflicts}
        analysed={summary.analysed}
        bitcoinOnly={instrument !== null && !isBitcoin(instrument)}
        onShow={onShow}
      />
    )
  } else if (status === 'error') {
    banner = (
      <p role="alert" className="flex items-center gap-2 text-xs">
        Could not load the analysis.
        <Button variant="outline" size="xs" onClick={onRetry}>
          Retry
        </Button>
      </p>
    )
  } else {
    banner = (
      <div
        role="status"
        aria-label="Loading the analysis"
        aria-busy="true"
        className="h-5 w-64 animate-pulse rounded-md bg-muted"
      />
    )
  }
  return (
    <div className="flex h-10 shrink-0 items-center gap-2 border-b bg-background px-3">
      <div className="flex min-w-0 flex-1 flex-col justify-center">
        {banner}
        {focusNote && <p className="truncate text-xs text-muted-foreground">{focusNote}</p>}
      </div>
      {!replayActive && (
        <Button variant="outline" size="sm" onClick={onReplay}>
          <History aria-hidden data-icon="inline-start" />
          Replay
        </Button>
      )}
      <Button variant="outline" size="sm" onClick={onSingle}>
        <LayoutGrid aria-hidden data-icon="inline-start" />1 chart
      </Button>
    </div>
  )
}
