import { ClipboardList, Layers, Waves } from 'lucide-react'
import { useContext } from 'react'

import { CitationContext, refKey } from '@/features/copilot/panel/citationContext'
import { refLabel, type CopilotRef } from '@/lib/copilot'
import { cn } from '@/lib/utils'

const ICONS = { scenario: Waves, gap: Layers, plan: ClipboardList }

/** A cited count, gap or plan: pressing it selects the item on the chart. */
export function CitationChip({ kind, id }: CopilotRef) {
  const citations = useContext(CitationContext)
  const ref = { kind, id }
  const key = refKey(ref)
  const missing = citations?.missing.has(key) ?? false
  const label = refLabel(ref)
  const Icon = ICONS[kind]
  return (
    <button
      type="button"
      aria-label={`${label}, show on the chart`}
      aria-busy={citations?.busy === key || undefined}
      aria-disabled={missing || undefined}
      onClick={() => !missing && citations?.open(ref)}
      className={cn(
        'price inline-flex items-center gap-1 rounded-md border bg-secondary px-1.5 align-baseline text-xs leading-5 whitespace-nowrap outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50 aria-busy:animate-pulse',
        missing && 'text-muted-foreground line-through hover:bg-secondary',
      )}
    >
      <Icon className="size-3" aria-hidden />
      {label}
    </button>
  )
}
