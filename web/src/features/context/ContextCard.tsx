import { Hint } from '@/components/Hint'
import { Skeleton } from '@/components/ui/skeleton'
import { useReleaseNow } from '@/features/context/api'
import { AboutReadings, MarketRows } from '@/features/context/MarketRows'
import {
  calendarNotes,
  dueReleases,
  nextPerEvent,
  RELEASE_NAMES,
  releaseTime,
  whenText,
  zoneName,
} from '@/features/context/releases'
import { label } from '@/features/help/terms'
import { isBitcoin } from '@/features/instruments/instruments'
import type { Releases } from '@/lib/releases'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

function NextRelease({ data, now }: { data: Releases; now: number }) {
  const [due] = dueReleases(data, now)
  const next = nextPerEvent(data, now)
  const main = due ?? next[0]
  if (!main) return null
  const others = next.filter((r) => r.event !== main.event)
  return (
    <div className="flex flex-col gap-0.5 border-t pt-2">
      <p className="text-xs text-muted-foreground">
        <Hint term="release">Next release</Hint>
      </p>
      <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
        <span className="font-medium">{RELEASE_NAMES[main.event]}</span>
        <span className={cn(due && 'text-warning')}>{whenText(main, now)}</span>
        <span className="price text-xs text-muted-foreground">
          {releaseTime(main, now)} {zoneName(main.ts)}
        </span>
      </p>
      {others.length > 0 && (
        <ul className="text-xs text-muted-foreground">
          {others.map((r) => (
            // Name on the left, time on the right: never read as one word.
            <li key={r.event} className="flex flex-wrap justify-between gap-x-3">
              <span>{RELEASE_NAMES[r.event]}</span>{' '}
              <span className="price">
                {releaseTime(r, now)} {zoneName(r.ts)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ReleaseRow() {
  const { data, isError, now } = useReleaseNow()
  if (!data) {
    return isError ? (
      <p className="text-sm text-muted-foreground">
        The release calendar is not available right now.
      </p>
    ) : (
      <div role="status" aria-label="Loading releases" className="flex flex-col gap-1">
        <Skeleton className="h-4 w-20" />
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-8 w-32" />
      </div>
    )
  }
  return (
    <>
      <NextRelease data={data} now={now} />
      {calendarNotes(data).map((note) => (
        <p key={note} className="text-xs text-muted-foreground">
          {note}
        </p>
      ))}
    </>
  )
}

/** What surrounds the market, beside the analysis and never part of it. */
export function ContextCard() {
  const instrument = useUi((s) => s.instrument)
  return (
    <section
      aria-label={label('market-mood')}
      data-context-card
      className="flex flex-col gap-1 border-b px-2 py-3 last:border-b-0"
    >
      <h2 className="px-1 text-xs text-muted-foreground">
        <Hint term="market-mood">{label('market-mood')}</Hint>
      </h2>
      <div className="flex flex-col gap-2 px-1">
        <div className="flex items-center gap-1">
          <p className="text-xs text-muted-foreground">Context, not a signal.</p>
          <AboutReadings />
        </div>
        {instrument !== null && !isBitcoin(instrument) && (
          <p className="text-xs">The two readings below are about Bitcoin only.</p>
        )}
        <MarketRows />
        <ReleaseRow />
      </div>
    </section>
  )
}
