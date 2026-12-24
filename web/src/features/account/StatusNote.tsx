import { CircleCheck, CircleX, Loader2, TriangleAlert, type LucideIcon } from 'lucide-react'
import type { ReactNode, Ref } from 'react'

import type { AccountStatus, Connection } from '@/lib/account'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'
import { ageText } from './format'
import { isOld } from './freshness'
import { checkingSlowly, shownStatus, statusText, type StatusText } from './statusText'

const WARNING = 'border-warning/60 bg-warning/10'
const BAD = 'border-destructive/60 bg-destructive/10'

function look(status: AccountStatus, old: boolean) {
  const looks: Record<AccountStatus, { icon: LucideIcon; iconClass?: string; box?: string }> = {
    checking: { icon: Loader2, iconClass: 'animate-spin motion-reduce:animate-none' },
    ok: old
      ? { icon: TriangleAlert, iconClass: 'text-warning', box: WARNING }
      : { icon: CircleCheck, iconClass: 'text-primary' },
    failing: { icon: TriangleAlert, iconClass: 'text-warning', box: WARNING },
    blocked: { icon: CircleX, iconClass: 'text-destructive', box: BAD },
    stopped: { icon: CircleX, iconClass: 'text-destructive', box: BAD },
  }
  return looks[status]
}

/** Instead of "Connected" when the server does not answer. */
const cannotReach = (lastSync: string | null, now: number): StatusText => ({
  title: 'The server cannot be reached',
  text:
    lastSync === null
      ? 'What you see may be out of date.'
      : `Your account was last fully read ${ageText(lastSync, now)}. The figures may have changed.`,
  action: null,
})

/** The state of a Bybit connection: what it is, and what to do about it. */
export function StatusNote({
  connection,
  now,
  isAdmin,
  unreachable,
  ref,
  children,
}: {
  connection: Connection
  now: number
  isAdmin: boolean
  /** The server has stopped answering. */
  unreachable?: boolean
  /** For moving the keyboard focus here. */
  ref?: Ref<HTMLDivElement>
  /** An extra line or links from the page. */
  children?: ReactNode
}) {
  const status = shownStatus(connection.status)
  const old = isOld(connection, now) || unreachable === true
  const { icon: Icon, iconClass, box } = look(status, old)
  const lost = unreachable === true && status === 'ok'
  const { title, text, action } = lost
    ? cannotReach(connection.last_sync_at, now)
    : statusText(connection, now)
  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="status"
      className={cn(
        'flex gap-2 rounded-lg border bg-card p-3 text-sm outline-none focus-visible:ring-3 focus-visible:ring-ring/50',
        box,
      )}
    >
      <Icon className={cn('mt-0.5 size-4 shrink-0', iconClass)} aria-hidden />
      <div className="flex min-w-0 flex-col gap-1">
        <p className="font-medium">{title}</p>
        <p>{text}</p>
        {action && <p>{action}</p>}
        {unreachable && !lost && <p>The server cannot be reached, so this may be out of date.</p>}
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
