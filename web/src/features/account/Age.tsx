import { Clock } from 'lucide-react'

import { cn } from '@/lib/utils'
import { ageText, dateTimeText } from './format'

/** How old a figure is. Figures of a connection that is not up to date say "Old". */
export function Age({
  iso,
  now,
  stale,
  className,
}: {
  iso: string
  now: number
  stale: boolean
  className?: string
}) {
  return (
    <time
      dateTime={iso}
      title={dateTimeText(iso)}
      className={cn(
        'inline-flex items-center gap-1 text-xs',
        stale ? 'text-warning' : 'text-muted-foreground',
        className,
      )}
    >
      {stale && <Clock className="size-3" aria-hidden />}
      {stale ? 'Old: read' : 'Read'} {ageText(iso, now)}
    </time>
  )
}
