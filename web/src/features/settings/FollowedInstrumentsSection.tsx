import { Star } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { QueryStates } from '@/components/QueryStates'
import { Switch } from '@/components/ui/switch'
import { useMe } from '@/features/auth/me'
import {
  instrumentDetail,
  instrumentName,
  instrumentTitle,
  isBitcoin,
  useListedInstruments,
} from '@/features/instruments/instruments'
import { cn } from '@/lib/utils'
import { FOLLOW_NONE } from './followNoneText'
import { errorMessage } from './messages'
import { Notice } from './Notice'
import { combineQueries, useSetWatchlist, useWatchlist } from './queries'
import { SettingsSkeleton } from './SettingsSkeleton'

/** The watched instruments you get plans and alerts for. Each switch saves at once. */
export function FollowedInstrumentsSection() {
  const me = useMe()
  const query = combineQueries(useListedInstruments(), useWatchlist())
  const save = useSetWatchlist()
  return (
    <QueryStates
      query={query}
      label="markets"
      skeleton={<SettingsSkeleton />}
      isEmpty={([list]) => list.length === 0}
      empty={
        <EmptyState
          icon={Star}
          title="No markets are watched"
          action={
            me.data?.role === 'admin' ? (
              <Link className="text-sm underline underline-offset-3" to="/settings/watched">
                Choose watched markets
              </Link>
            ) : undefined
          }
        >
          There is nothing to follow yet. An admin chooses which markets are analysed.
        </EmptyState>
      }
    >
      {([list, watchlist]) => {
        // The new position shows while it saves; a failure puts the saved one back.
        const shown = new Set(save.isPending ? save.variables : watchlist.instruments)
        const toggle = (key: string, follow: boolean) => {
          const next = new Set(shown)
          if (follow) next.add(key)
          else next.delete(key)
          save.mutate(list.map((i) => i.key).filter((k) => next.has(k)))
        }
        return (
          <div className="flex flex-col gap-3">
            {shown.size === 0 && <Notice>{FOLLOW_NONE}</Notice>}
            {save.isError && (
              <p role="alert" className="text-sm text-destructive">
                {errorMessage(save.error)}
              </p>
            )}
            <p className="text-sm text-muted-foreground">
              Switch a market on to get its alerts. Each switch saves at once.
            </p>
            {list.some((i) => !isBitcoin(i.symbol)) && (
              <p className="text-sm text-muted-foreground">
                Trade plans are made for Bitcoin only.
              </p>
            )}
            <ul className="divide-y overflow-hidden rounded-lg border bg-card">
              {list.map((i) => (
                <li key={i.key}>
                  <label className="flex min-h-14 items-center justify-between gap-4 px-4 py-2">
                    <span className="flex flex-col">
                      {/* A symbol is set as figures are, a name as words. */}
                      <span
                        className={cn(
                          'text-sm font-medium',
                          instrumentTitle(i) === i.symbol && 'price',
                        )}
                      >
                        {instrumentTitle(i)}
                      </span>
                      <span className="text-xs text-muted-foreground">{instrumentDetail(i)}</span>
                    </span>
                    <Switch
                      aria-label={`Follow ${instrumentName(i)}`}
                      checked={shown.has(i.key)}
                      disabled={save.isPending}
                      onCheckedChange={(on) => toggle(i.key, on)}
                    />
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )
      }}
    </QueryStates>
  )
}
