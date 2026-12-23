import { ClipboardList, Layers, Waves } from 'lucide-react'
import { useContext } from 'react'

import { CitationContext, refKey } from '@/features/copilot/panel/citationContext'
import { TOUCH_HEIGHT, TOUCH_WIDTH } from '@/features/copilot/touch'
import { venueLabel } from '@/features/instruments/instruments'
import { refLabel, type CopilotRef } from '@/lib/copilot'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const ICONS = { scenario: Waves, gap: Layers, plan: ClipboardList }

/** "BTCUSDT Bybit perp" for a count of another market than the chart's: "1d #1" alone would mislead. */
function otherMarket({ kind, id }: CopilotRef, chart: string | null): string | null {
  const found = /^(.+)-([a-z0-9]+)-([a-z]+)-\d+[mhdw]-\d+$/.exec(id)
  if (kind !== 'scenario' || !found || chart === null) return null
  const [, symbol, venue, market] = found
  if (`${symbol}-${venue}-${market}` === chart.toLowerCase().replace('@', '-')) return null
  return `${symbol!.toUpperCase()} ${venueLabel(venue!)} ${market}`
}

/** A cited count, gap or plan: pressing it selects the item on the chart. */
export function CitationChip({ kind, id }: CopilotRef) {
  const citations = useContext(CitationContext)
  const chart = useUi((s) => s.instrument)
  const ref = { kind, id }
  const key = refKey(ref)
  const missing = citations?.missing.has(key) ?? false
  const label = [otherMarket(ref, chart), refLabel(ref)].filter(Boolean).join(' ')
  const Icon = ICONS[kind]
  return (
    <button
      type="button"
      aria-label={`${label}, show on the chart`}
      aria-busy={citations?.busy === key || undefined}
      aria-disabled={missing || undefined}
      onClick={() => !missing && citations?.open(ref)}
      // On touch the button is taller than the pill, so only lines with a chip grow.
      className={cn(
        'group price inline-flex items-center justify-center align-baseline whitespace-nowrap outline-none aria-busy:animate-pulse',
        TOUCH_HEIGHT,
        TOUCH_WIDTH,
      )}
    >
      <span
        className={cn(
          'inline-flex items-center gap-1 rounded-md border bg-secondary px-1.5 text-xs leading-5 group-hover:bg-accent group-focus-visible:ring-3 group-focus-visible:ring-ring/50',
          missing && 'text-muted-foreground line-through group-hover:bg-secondary',
        )}
      >
        <Icon className="size-3" aria-hidden />
        {label}
      </span>
    </button>
  )
}
