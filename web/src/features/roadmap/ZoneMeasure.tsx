import { useState } from 'react'

import { ErrorState } from '@/components/ErrorState'
import { Hint } from '@/components/Hint'
import { ListSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { instrumentName, useInstruments } from '@/features/instruments/instruments'
import { useZoneMeasure } from '@/features/roadmap/engineApi'
import { askedZoneText, levelRange } from '@/features/roadmap/engineText'
import { formatClock } from '@/lib/format'
import type { LevelFound, Zone, ZoneMeasure as Measured } from '@/lib/roadMaps'

const SOURCES: Record<LevelFound['source'], string> = {
  target: 'Wave target',
  gap: 'CME gap',
  retracement: 'Retracement',
}

function Level({ level, where }: { level: LevelFound; where?: string }) {
  return (
    <li className="text-sm">
      <span className="price font-medium">
        {where ? `${where}: ` : 'Price '}
        {levelRange(level)}
      </span>
      <span className="block text-muted-foreground">
        {SOURCES[level.source]}: {level.text}
      </span>
    </li>
  )
}

const percent = (fraction: number) => `${(Math.abs(fraction) * 100).toFixed(1)}%`

function Result({ result }: { result: Measured }) {
  const { inside, below, above, series } = result
  const instruments = useInstruments().data ?? []
  const found = instruments.find((i) => i.key === series)
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm font-medium">
        {inside.length === 0
          ? `The app knows no level in ${askedZoneText(result)}`
          : `Levels the app knows in ${askedZoneText(result)}`}
      </p>
      <ul className="flex flex-col gap-1.5">
        {inside.map((level) => (
          <Level key={`${level.low} ${level.text}`} level={level} />
        ))}
        {inside.length === 0 && below && (
          <Level level={below} where={`Nearest below, ${percent(below.distance_pct)} under`} />
        )}
        {inside.length === 0 && above && (
          <Level level={above} where={`Nearest above, ${percent(above.distance_pct)} over`} />
        )}
      </ul>
      {series !== result.instrument && (
        <p className="text-sm text-muted-foreground">
          Wave targets and swing retracements are those of {found ? instrumentName(found) : series};
          prices can differ a little.
        </p>
      )}
      {result.left_out > 0 && (
        <p className="text-sm text-muted-foreground">
          {result.left_out} more, further from the middle of the zone.
        </p>
      )}
      {result.notes.map((note) => (
        <p key={note} className="text-sm text-muted-foreground">
          {note}
        </p>
      ))}
      {result.stale.map((s) => (
        <p key={s.timeframe} className="text-sm text-muted-foreground">
          The {s.timeframe} counts are from {formatClock(s.as_of)} and may be out of date.
        </p>
      ))}
      <p className="text-xs text-muted-foreground">
        A level shows where a number comes from, not that price will go there.{' '}
        <Hint term="target" bare />
      </p>
    </div>
  )
}

/** The stored levels in a zone, from GET /zone-measure. */
export function ZoneResult({ zone }: { zone: Zone }) {
  const query = useZoneMeasure(zone)
  if (query.data) return <Result result={query.data} />
  if (query.isError) {
    return <ErrorState compact error={query.error} onRetry={() => void query.refetch()} />
  }
  return <ListSkeleton rows={3} label="levels" />
}

/** "What is in this zone?": asked on demand, and put away when the zone changes. */
export function ZoneMeasure({ zone }: { zone: Zone | null }) {
  const [asked, setAsked] = useState<string | null>(null)
  const key = zone && JSON.stringify(zone)
  const open = key !== null && asked === key
  return (
    <div className="flex flex-col gap-2">
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="self-start"
        disabled={zone === null}
        aria-expanded={open}
        onClick={() => setAsked(open ? null : key)}
      >
        What is in this zone?
      </Button>
      {zone === null && (
        <p className="text-xs text-muted-foreground">
          Needs a valid price. With two, the lower one goes first.
        </p>
      )}
      {open && <ZoneResult zone={zone!} />}
    </div>
  )
}
