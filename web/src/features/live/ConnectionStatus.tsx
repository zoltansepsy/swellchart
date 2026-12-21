import { cn } from '@/lib/utils'
import { useLive, type ConnectionStatus as Status } from '@/stores/live'

const LABELS: Record<Status, string> = {
  idle: 'Live',
  live: 'Live',
  connecting: 'Connecting…',
  reconnecting: 'Reconnecting…',
  offline: 'Offline',
}

/** A dot and a word for a connection state. The word carries the state, not the colour. */
export function ConnectionIndicator({ status, compact }: { status: Status; compact?: boolean }) {
  const ok = status === 'live' || status === 'idle'
  return (
    <span role="status" className="flex items-center gap-1.5 text-xs text-muted-foreground">
      <span
        aria-hidden
        className={cn('size-2 rounded-full', ok ? 'bg-muted-foreground' : 'bg-warning')}
      />
      <span className={cn(compact && 'sr-only')}>{LABELS[status]}</span>
    </span>
  )
}

/** The live-update connection of this session. */
export function ConnectionStatus({ compact }: { compact?: boolean }) {
  const status = useLive((s) => s.connection)
  return <ConnectionIndicator status={status} compact={compact} />
}
