/** Row 3: warnings and notes in two lines of words, only when there is one. */
import { AlertTriangle, ChevronRight } from 'lucide-react'

import { warningRow } from '@/features/chart/bar/notes'
import { cn } from '@/lib/utils'

/** About a character of the 12 px font. */
const CHARACTER = 6.3

export function PhoneNotes({
  warnings,
  notes,
  old,
  onOpen,
}: {
  warnings: readonly string[]
  notes: readonly string[]
  /** The prices are old: the row is tinted. */
  old: boolean
  onOpen: () => void
}) {
  const width = typeof window === 'undefined' ? 390 : window.innerWidth
  const row = warningRow(warnings, notes, (line) => line.length * CHARACTER <= width - 56)
  if (!row) return null
  const second = [...row.second, row.more].filter(Boolean).join(' · ')
  return (
    <button
      type="button"
      data-testid="phone-warnings"
      onClick={onOpen}
      className={cn(
        'flex min-h-11 w-full items-center gap-2 px-3 text-left text-xs focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset',
        old && 'bg-warning/12',
      )}
    >
      {warnings.length > 0 && (
        <AlertTriangle aria-hidden className="size-3.5 shrink-0 text-warning" />
      )}
      <span className="min-w-0 flex-1">
        <span className="block">{row.first}</span>
        {second && <span className="block">{second}</span>}
      </span>
      <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    </button>
  )
}
