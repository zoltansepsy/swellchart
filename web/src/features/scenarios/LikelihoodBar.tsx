import { SCENARIO_BG, isTopRank } from '@/features/scenarios/format'
import { cn } from '@/lib/utils'

interface LikelihoodBarProps {
  /** 0 to 1: the share itself, not a share of the best count. */
  value: number
  rank: number | null | undefined
  className?: string
  /** Set on the inspector's bar; elsewhere the % next to it carries the value. */
  meter?: boolean
}

/** A bar of relative likelihood among current counts (not a probability). */
export function LikelihoodBar({ value, rank, className, meter = false }: LikelihoodBarProps) {
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100)
  return (
    <span
      {...(meter
        ? {
            role: 'meter',
            'aria-valuemin': 0,
            'aria-valuemax': 100,
            'aria-valuenow': percent,
            'aria-label': 'Relative likelihood among current counts',
          }
        : { 'aria-hidden': true })}
      className={cn('block h-1.5 w-10 overflow-hidden rounded-full bg-muted', className)}
    >
      <span
        className={cn(
          'block h-full rounded-full',
          isTopRank(rank) ? SCENARIO_BG[rank] : 'bg-primary',
        )}
        style={{ width: `max(2px, ${percent}%)` }}
      />
    </span>
  )
}
