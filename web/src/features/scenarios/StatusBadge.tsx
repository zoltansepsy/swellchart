import { statusLabel } from '@/features/scenarios/format'
import type { ScenarioStatus } from '@/lib/contract'
import { cn } from '@/lib/utils'

const TONE: Partial<Record<ScenarioStatus, string>> = {
  active: 'text-primary',
  target_hit: 'text-target',
  invalidated: 'text-invalidation',
}

export function StatusBadge({ status }: { status: ScenarioStatus | null | undefined }) {
  return (
    <span
      className={cn(
        'rounded-md border px-1.5 py-0.5 text-xs',
        (status && TONE[status]) ?? 'text-muted-foreground',
      )}
    >
      {statusLabel(status)}
    </span>
  )
}
