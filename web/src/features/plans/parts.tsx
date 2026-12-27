import {
  ArrowDownRight,
  ArrowUpRight,
  CheckCheck,
  CircleCheck,
  CircleDashed,
  CircleX,
  Clock,
  Crosshair,
  type LucideIcon,
} from 'lucide-react'

import { sideWord } from '@/features/plans/format'
import { PLAN_STATUS_LABELS, type PlanStatus } from '@/lib/plans'
import type { Side } from '@/lib/sizing'
import { cn } from '@/lib/utils'

export function SideBadge({ side }: { side: Side }) {
  const Icon = side === 'long' ? ArrowUpRight : ArrowDownRight
  return (
    <span
      className={cn(
        'inline-flex items-center gap-0.5 font-medium',
        side === 'long' ? 'text-bull' : 'text-bear',
      )}
    >
      <Icon aria-hidden className="size-4" />
      {sideWord(side)}
    </span>
  )
}

const STATUS: Record<PlanStatus, { icon: LucideIcon; className?: string }> = {
  proposed: { icon: CircleDashed },
  armed: { icon: Crosshair, className: 'font-medium text-foreground' },
  taken: { icon: CircleCheck },
  closed: { icon: CheckCheck, className: 'text-muted-foreground' },
  expired: { icon: Clock, className: 'text-muted-foreground' },
  dismissed: { icon: CircleX, className: 'text-muted-foreground' },
}

export function PlanStatusBadge({ status }: { status: PlanStatus }) {
  const { icon: Icon, className } = STATUS[status]
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs',
        className,
      )}
    >
      <Icon aria-hidden className="size-3" />
      {PLAN_STATUS_LABELS[status]}
    </span>
  )
}
