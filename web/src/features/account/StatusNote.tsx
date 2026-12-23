import { CircleCheck, CircleX, Loader2, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

import type { AccountStatus, Connection } from '@/lib/account'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'
import { checkingSlowly, shownStatus, statusText } from './statusText'

const WARNING = 'border-warning/60 bg-warning/10'
const BAD = 'border-destructive/60 bg-destructive/10'

function look(status: AccountStatus, stale: boolean) {
  const looks: Record<AccountStatus, { icon: LucideIcon; iconClass?: string; box?: string }> = {
    checking: { icon: Loader2, iconClass: 'animate-spin motion-reduce:animate-none' },
    ok: stale
      ? { icon: TriangleAlert, iconClass: 'text-warning', box: WARNING }
      : { icon: CircleCheck, iconClass: 'text-primary' },
    failing: { icon: TriangleAlert, iconClass: 'text-warning', box: WARNING },
    blocked: { icon: CircleX, iconClass: 'text-destructive', box: BAD },
    stopped: { icon: CircleX, iconClass: 'text-destructive', box: BAD },
  }
  return looks[status]
}

/** The state of a Bybit connection: what it is, and what to do about it. */
export function StatusNote({
  connection,
  now,
  isAdmin,
  children,
}: {
  connection: Connection
  now: number
  isAdmin: boolean
  /** An extra line or links from the page. */
  children?: ReactNode
}) {
  const status = shownStatus(connection.status)
  const { icon: Icon, iconClass, box } = look(status, connection.stale)
  const { title, text, action } = statusText(connection, now)
  return (
    <div role="status" className={cn('flex gap-2 rounded-lg border bg-card p-3 text-sm', box)}>
      <Icon className={cn('mt-0.5 size-4 shrink-0', iconClass)} aria-hidden />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-medium">{title}</p>
        <p>{text}</p>
        {action && <p>{action}</p>}
        {status === 'failing' && connection.failing_since && (
          <p className="text-muted-foreground">
            Failing since {formatClock(connection.failing_since, new Date(now))}.
          </p>
        )}
        {isAdmin && checkingSlowly(connection, now) && (
          <p className="text-muted-foreground">
            Admin: check that the worker is running and has BYBIT_KEY_SEAL_PRIVATE_KEY.
          </p>
        )}
        {children}
      </div>
    </div>
  )
}
