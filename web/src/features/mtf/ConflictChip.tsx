import { AlertTriangle } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { conflictLabel, conflictsFor, otherSide } from '@/features/mtf/conflicts'
import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import type { Timeframe } from '@/lib/contract'
import { useUi } from '@/stores/ui'

/**
 * The single chart's conflict marker, in its legend on every layout: "⚠ Conflict with 1d". It
 * opens the explanation, and on desktop the 2 × 2 grid. Renders nothing without a conflict.
 */
export function ConflictChip({
  instrument,
  timeframe,
}: {
  instrument: string
  timeframe: Timeframe
}) {
  const layoutMode = useUi((s) => s.layoutMode)
  const query = useAnalysisSummary(instrument, {
    asOf: null,
    focus: null,
    focusTf: null,
    enabled: true,
  })
  const summary = usableAt(query.data, null)
  const conflicts = summary ? conflictsFor(summary.conflicts, timeframe) : []
  if (conflicts.length === 0) return null
  const partners = [...new Set(conflicts.map((c) => otherSide(c, timeframe)))].join(' and ')
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          variant="outline"
          size="xs"
          aria-label={`Conflict with ${partners}: ${conflicts.map((c) => conflictLabel(c, timeframe)).join('. ')}`}
        >
          <AlertTriangle className="text-warning" aria-hidden />
          Conflict with {partners}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-96 max-w-[90vw]">
        <p className="mb-2 text-xs font-medium">Timeframes disagree</p>
        <ul className="flex flex-col gap-2 text-xs">
          {conflicts.map((c) => (
            <li key={`${c.higher_scenario_id}-${c.lower_scenario_id}`}>
              <span className="font-medium">{conflictLabel(c, timeframe)}</span>
              <span className="block text-muted-foreground">{c.summary}</span>
            </li>
          ))}
        </ul>
        {layoutMode === 'desktop' && (
          <Button
            variant="outline"
            size="xs"
            className="mt-3"
            onClick={() => useUi.getState().setChartLayout('grid')}
          >
            Open 2 × 2
          </Button>
        )}
      </PopoverContent>
    </Popover>
  )
}
