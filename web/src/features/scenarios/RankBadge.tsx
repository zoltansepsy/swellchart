import { SCENARIO_BG, isTopRank } from '@/features/scenarios/format'
import { cn } from '@/lib/utils'

/** The count's rank in its colour. The digit is always written: colour is never the only cue. */
export function RankBadge({
  rank,
  className,
}: {
  rank: number | null | undefined
  className?: string
}) {
  const top = isTopRank(rank)
  return (
    <span
      className={cn(
        'price inline-flex size-5 shrink-0 items-center justify-center rounded-full text-xs font-semibold',
        top ? `${SCENARIO_BG[rank]} text-background` : 'bg-muted text-muted-foreground',
        className,
      )}
    >
      {rank ?? '–'}
    </span>
  )
}
