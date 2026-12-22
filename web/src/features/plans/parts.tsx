import {
  ArrowDownRight,
  ArrowUpRight,
  CheckCheck,
  CircleCheck,
  CircleDashed,
  CircleX,
  Clock,
  Crosshair,
  TriangleAlert,
  type LucideIcon,
} from 'lucide-react'

import { sideWord } from '@/features/plans/format'
import { formatPrice } from '@/lib/format'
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

export function CounterTrendBadge() {
  return (
    <span className="inline-flex items-center gap-1 text-xs text-warning">
      <TriangleAlert aria-hidden className="size-3" />
      Counter-trend
    </span>
  )
}

/** A perpetual price with the analysed series' approximate equivalent beside it. */
export function PriceWithSpot({
  perp,
  spot,
  decimals,
  spotDecimals,
  label,
}: {
  perp: number
  spot: number
  decimals: number
  spotDecimals: number
  /** "spot" or "CME". */
  label: string
}) {
  return (
    <>
      <span className="price">{formatPrice(perp, decimals)}</span>{' '}
      <span className="price text-xs whitespace-nowrap text-muted-foreground">
        ≈ {formatPrice(spot, spotDecimals)} {label}
      </span>
    </>
  )
}
