import { AlertTriangle, ChevronRight, Eye } from 'lucide-react'
import { Fragment } from 'react'
import { Link, useMatch } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { label } from '@/features/help/terms'
import {
  delayText,
  instrumentDetail,
  instrumentTitle,
  isBitcoin,
  plainName,
  useListedInstruments,
} from '@/features/instruments/instruments'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const KINDS = ['spot', 'perp', 'continuous', 'future']

/** Bitcoin as listed; ether spot, perpetual, futures; then S&P 500 and the rest. */
function groups(list: Instrument[]) {
  const ether = list.filter((i) => plainName(i.symbol) === 'Ether')
  const other = list.filter((i) => !isBitcoin(i.symbol) && !ether.includes(i))
  return [
    { name: 'Bitcoin', group: list.filter((i) => isBitcoin(i.symbol)) },
    { name: 'Ether', group: ether.sort((a, b) => KINDS.indexOf(a.kind) - KINDS.indexOf(b.kind)) },
    {
      name: 'Other markets',
      group: other.sort((a, b) => Number(b.symbol === 'ES') - Number(a.symbol === 'ES')),
    },
  ].filter(({ group }) => group.length > 0)
}

/** The watched instruments, Bitcoin first. Choosing one sets it for the chart and every screen. */
export function WatchList({ onSelect }: { onSelect?: (key: string) => void }) {
  const query = useListedInstruments()
  const current = useUi((s) => s.instrument)
  const setInstrument = useUi((s) => s.setInstrument)

  // Its screen is open: then no market is the current one.
  const atCap = useMatch('/market-cap') !== null

  return (
    <>
      <QueryStates
        query={query}
        label="watchlist"
        compact
        skeleton={<ListSkeleton rows={6} label="watchlist" />}
        empty={<EmptyState compact icon={Eye} title="No instruments are watched" />}
      >
        {(list) => (
          <ul aria-label="Watchlist" className="flex flex-col gap-0.5 p-2">
            {groups(list).map(({ name, group }) => (
              <Fragment key={name}>
                {/* A name between the rows, not an entry of the list. */}
                <li role="presentation" className="px-3 pt-1 text-xs text-muted-foreground">
                  {name}
                </li>
                {group.map((i) => {
                  const selected = !atCap && i.key === current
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
                            {instrumentTitle(i) === i.symbol ? (
                              <span className="price">{i.symbol}</span>
                            ) : (
                              instrumentTitle(i)
                            )}
                          </span>
                          <span className="text-xs text-muted-foreground">
                            {instrumentDetail(i)}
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
      {/* No market to chart here: it opens a screen of its own, also with no market watched. */}
      <div className="flex flex-col gap-0.5 px-2 pb-2">
        <p className="px-3 pt-1 text-xs text-muted-foreground">Whole crypto market</p>
        {/* One short line, so that the market context below keeps its room. */}
        <Tooltip>
          <TooltipTrigger asChild>
            <Link
              to="/market-cap"
              aria-label="Total market cap, all crypto"
              aria-current={atCap ? 'page' : undefined}
              onClick={() => onSelect?.('market-cap')}
              className={cn(
                'relative flex min-h-10 w-full items-center gap-2 rounded-lg px-3 py-2 text-sm outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50',
                atCap && 'bg-accent',
              )}
            >
              {atCap && (
                <span
                  aria-hidden
                  className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-primary"
                />
              )}
              <span className="min-w-0 flex-1 truncate font-medium">Total market cap</span>
              <ChevronRight className="size-4 shrink-0 text-muted-foreground" aria-hidden />
            </Link>
          </TooltipTrigger>
          <TooltipContent side="right">{label('market-cap')}</TooltipContent>
        </Tooltip>
      </div>
    </>
  )
}
