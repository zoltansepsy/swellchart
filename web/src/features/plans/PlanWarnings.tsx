import { TriangleAlert } from 'lucide-react'

import { readLongAgo } from '@/features/account/statusText'
import { stampText } from '@/features/account/text'
import { useServerNow } from '@/features/account/useServerNow'
import { sortWarnings, warningInfo } from '@/features/plans/format'
import type { Plan } from '@/lib/plans'
import { cn } from '@/lib/utils'

/**
 * What is wrong, worst first. The server's message has the figures; the action says what the
 * member can do. On old position figures nothing is red, and every position message says from when
 * they are.
 */
export function PlanWarnings({ plan }: { plan: Plan }) {
  const at = useServerNow()
  if (plan.warnings.length === 0) return null
  const position = plan.position
  const old = !!position && (position.old || readLongAgo(position.read_at, at))
  return (
    <ul aria-label="Warnings" className="flex flex-col gap-1.5">
      {sortWarnings(plan.warnings).map((w, i) => {
        const info = warningInfo(w.code)
        const aboutPosition = w.code.startsWith('position_')
        const severe = info.severe && !old
        // The page can be open for longer than the server's answer stays fresh.
        const asOf =
          old && aboutPosition && !w.message.includes('As of ')
            ? ` As of ${stampText(position.read_at)}.`
            : ''
        return (
          <li key={i} className="flex gap-2 text-sm">
            <TriangleAlert
              aria-hidden
              className={cn('mt-0.5 size-4 shrink-0', severe ? 'text-destructive' : 'text-warning')}
            />
            <p className="min-w-0 break-words">
              <span className={cn('font-medium', severe && 'text-destructive')}>{info.title}.</span>{' '}
              {w.message}
              {asOf}
              {info.action && <span className="text-muted-foreground"> {info.action}</span>}
            </p>
          </li>
        )
      })}
    </ul>
  )
}
