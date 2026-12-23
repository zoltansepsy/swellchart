import { Ban, Check, Clock, Loader, X, type LucideIcon } from 'lucide-react'

import { STATUS_WORDS } from '@/features/backtests/startForm'
import type { BacktestStatus } from '@/lib/backtests'
import { cn } from '@/lib/utils'

const capital = (word: string) => word.charAt(0).toUpperCase() + word.slice(1)

const STATUS: Record<BacktestStatus, { label: string; icon: LucideIcon; className: string }> = {
  queued: { label: capital(STATUS_WORDS.queued), icon: Clock, className: 'text-muted-foreground' },
  running: { label: capital(STATUS_WORDS.running), icon: Loader, className: 'text-foreground' },
  succeeded: { label: capital(STATUS_WORDS.succeeded), icon: Check, className: 'text-foreground' },
  failed: { label: capital(STATUS_WORDS.failed), icon: X, className: 'text-destructive' },
  cancelled: {
    label: capital(STATUS_WORDS.cancelled),
    icon: Ban,
    className: 'text-muted-foreground',
  },
}

export function RunStatusBadge({ status }: { status: BacktestStatus }) {
  const { label, icon: Icon, className } = STATUS[status]
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium',
        className,
      )}
    >
      <Icon className="size-3.5" aria-hidden />
      {label}
    </span>
  )
}
