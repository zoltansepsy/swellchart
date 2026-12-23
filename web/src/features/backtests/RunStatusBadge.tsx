import { Ban, Check, Clock, Loader, X, type LucideIcon } from 'lucide-react'

import type { BacktestStatus } from '@/lib/backtests'
import { cn } from '@/lib/utils'

const STATUS: Record<BacktestStatus, { label: string; icon: LucideIcon; className: string }> = {
  queued: { label: 'Queued', icon: Clock, className: 'text-muted-foreground' },
  running: { label: 'Running', icon: Loader, className: 'text-foreground' },
  succeeded: { label: 'Finished', icon: Check, className: 'text-foreground' },
  failed: { label: 'Failed', icon: X, className: 'text-destructive' },
  cancelled: { label: 'Cancelled', icon: Ban, className: 'text-muted-foreground' },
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
