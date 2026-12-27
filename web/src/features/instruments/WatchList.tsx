import { AlertTriangle, Eye } from 'lucide-react'
import { Fragment } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import {
  delayText,
  instrumentLabel,
  plainName,
  useInstruments,
} from '@/features/instruments/instruments'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const isBitcoin = (i: Instrument) => plainName(i.symbol).endsWith('Bitcoin')

/** The watched instruments, Bitcoin first. Choosing one sets it for the chart and every screen. */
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
          {[
            { name: 'Bitcoin', group: list.filter(isBitcoin) },
            { name: 'Other markets', group: list.filter((i) => !isBitcoin(i)) },
          ]
            .filter(({ group }) => group.length > 0)
            .map(({ name, group }) => (
              <Fragment key={name}>
                {/* A name between the rows, not an entry of the list. */}
                <li role="presentation" className="px-3 pt-1 text-xs text-muted-foreground">
                  {name}
                </li>
                {group.map((i) => {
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
                          <span className="font-medium">
                            {/* Only a CME instrument is a futures contract. */}
                            {plainName(i.symbol) === 'Bitcoin' ? (
                              <span className="price">{i.symbol}</span>
                            ) : (
                              `${plainName(i.symbol)}${i.venue === 'cme' ? ' futures' : ''}`
                            )}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {plainName(i.symbol) !== 'Bitcoin' && `${i.symbol}, `}
                            {instrumentLabel(i)}
                          </span>
                          {delay && (
                            <span className="text-xs text-muted-foreground">
                              Data arrives {delay} late
                            </span>
                          )}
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
              </Fragment>
            ))}
        </ul>
      )}
    </QueryStates>
  )
}
