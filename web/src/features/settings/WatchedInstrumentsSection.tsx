import { useState } from 'react'

import { QueryStates } from '@/components/QueryStates'
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Switch } from '@/components/ui/switch'
import {
  instrumentDetail,
  instrumentName,
  instrumentTitle,
  useInstruments,
  withData,
} from '@/features/instruments/instruments'
import type { AdminInstrument } from '@/lib/watchlist'
import { cn } from '@/lib/utils'
import { errorMessage } from './messages'
import { useAllInstruments, useSetWatched } from './queries'
import { SettingsSkeleton } from './SettingsSkeleton'

const REQUIRED: Record<string, string> = {
  'data.wave_series_btc': 'The Bitcoin wave series in the analysis settings: change that first',
  'data.plan_instrument': 'The plan market in the analysis settings: change that first',
}

/** What is analysed and offered to members. Watching saves at once; unwatching asks first. */
export function WatchedInstrumentsSection() {
  const query = useAllInstruments()
  const save = useSetWatched()
  const watchedList = useInstruments().data ?? []
  const listed = new Set(withData(watchedList).map((i) => i.key))
  const unlisted = new Set(watchedList.map((i) => i.key).filter((key) => !listed.has(key)))
  const [confirming, setConfirming] = useState<AdminInstrument | null>(null)

  const stop = async (instrument: AdminInstrument) => {
    try {
      await save.mutateAsync({ key: instrument.key, watched: false })
    } catch {
      // Shown below from the mutation's error.
    }
    setConfirming(null)
  }

  return (
    <QueryStates query={query} label="markets" skeleton={<SettingsSkeleton />}>
      {(list) => (
        <div className="flex flex-col gap-3">
          <p className="text-sm text-muted-foreground">
            A watched market is analysed, and members can follow it. Switching on saves at once.
          </p>
          {save.isError && (
            <p role="alert" className="text-sm text-destructive">
              {errorMessage(save.error)}
            </p>
          )}
          <ul className="divide-y overflow-hidden rounded-lg border bg-card">
            {/* Contract months are filled in by the data job, not chosen. One that is watched
                stays, so that it can be switched off. */}
            {list
              .filter((i) => i.kind !== 'future' || i.watched)
              .map((i) => {
                const pending = save.isPending && save.variables.key === i.key
                const watched = pending ? save.variables.watched : i.watched
                const locked = i.watched && i.required_by.length > 0
                return (
                  <li key={i.key}>
                    <label className="flex min-h-14 items-center justify-between gap-4 px-4 py-2">
                      <span className="flex min-w-0 flex-col">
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
                        {i.watched && unlisted.has(i.key) && (
                          <span className="text-xs text-muted-foreground">
                            No data yet, so it is not listed
                          </span>
                        )}
                        {locked && (
                          <span className="text-xs text-muted-foreground">
                            {REQUIRED[i.required_by[0]!] ?? 'Named in the analysis settings'}
                          </span>
                        )}
                      </span>
                      <Switch
                        aria-label={`Watch ${instrumentName(i)}`}
                        checked={watched}
                        disabled={save.isPending || locked}
                        onCheckedChange={(on) =>
                          on ? save.mutate({ key: i.key, watched: true }) : setConfirming(i)
                        }
                      />
                    </label>
                  </li>
                )
              })}
          </ul>
          <AlertDialog open={confirming !== null} onOpenChange={(o) => !o && setConfirming(null)}>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>
                  Stop analysing {confirming && instrumentTitle(confirming)}?
                </AlertDialogTitle>
                <AlertDialogDescription>
                  Members stop seeing it and get no plans or alerts for it. Who follows it is kept
                  for when it is watched again.
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Keep watching</AlertDialogCancel>
                <Button
                  variant="destructive"
                  onClick={() => confirming && void stop(confirming)}
                  disabled={save.isPending}
                >
                  Stop watching
                </Button>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
      )}
    </QueryStates>
  )
}
