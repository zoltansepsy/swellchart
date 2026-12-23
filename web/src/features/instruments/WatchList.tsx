import { AlertTriangle, Eye } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { delayText, instrumentLabel, useInstruments } from '@/features/instruments/instruments'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/** The watched instruments. Choosing one sets it for the chart and every screen. */
export function WatchList({ onSelect }: { onSelect?: (key: string) => void }) {
  const query = useInstruments()
  const current = useUi((s) => s.instrument)
  const setInstrument = useUi((s) => s.setInstrument)

  return (
    <QueryStates
      query={query}
      label="watchlist"
      compact
      skeleton={<ListSkeleton rows={6} label="watchlist" />}
      empty={<EmptyState compact icon={Eye} title="No instruments are watched" />}
    >
      {(list) => (
        <ul aria-label="Watchlist" className="flex flex-col gap-0.5 p-2">
          {list.map((i) => {
            const selected = i.key === current
            const delay = delayText(i)
            return (
              <li key={i.key}>
                <button
                  type="button"
                  aria-current={selected || undefined}
                  onClick={() => {
                    setInstrument(i.key)
                    onSelect?.(i.key)
                  }}
                  className={cn(
                    'relative flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50',
                    selected && 'bg-accent',
                  )}
                >
                  {selected && (
                    <span
                      aria-hidden
                      className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-primary"
                    />
                  )}
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="price font-medium">{i.symbol}</span>
                    <span className="text-xs text-muted-foreground">
                      {instrumentLabel(i)}
                      {delay && ` · ${delay} late`}
                    </span>
                  </span>
                  {i.feed_status === 'stale' && (
                    <span className="flex items-center gap-1 text-xs">
                      <AlertTriangle className="size-3 text-warning" aria-hidden />
                      stale
                    </span>
                  )}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </QueryStates>
  )
}
