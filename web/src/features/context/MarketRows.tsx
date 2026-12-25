import { Info } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { Skeleton } from '@/components/ui/skeleton'
import { useMarketNow } from '@/features/context/api'
import { HistoryLine } from '@/features/context/HistoryLine'
import {
  CROWD_WORDS,
  formatIndex,
  formatRatio,
  isMarked,
  readingNotes,
  SOURCE_NAMES,
  VOLATILITY_WORDS,
} from '@/features/context/readings'
import type { CrowdWord, MarketReading, VolatilityWord } from '@/lib/marketContext'
import { cn } from '@/lib/utils'

function Row<Word extends CrowdWord | VolatilityWord>({
  label,
  reading,
  words,
  format,
  notes,
}: {
  label: string
  reading: MarketReading<Word>
  words: Record<Word, string>
  format: (value: number) => string
  notes: string[]
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-col">
      <p className="text-xs text-muted-foreground">{label}</p>
      <div className="flex items-center gap-2">
        <p className="flex shrink-0 items-baseline gap-x-2 text-sm">
          <span className="price font-medium">
            {reading.value === null ? '—' : format(reading.value)}
          </span>
          {reading.reading && (
            <span className={cn(isMarked(reading.reading) && 'text-warning')}>
              {words[reading.reading]}
            </span>
          )}
        </p>
        {reading.mean !== null && (
          <div className="min-w-0 flex-1">
            <HistoryLine history={reading.history} mean={reading.mean} format={format} />
          </div>
        )}
      </div>
      {notes.map((note) => (
        <p key={note} className="text-xs">
          {note}
        </p>
      ))}
    </div>
  )
}

/** What the two readings count, behind one button: the rows keep to their values. */
export function AboutReadings() {
  const { data } = useMarketNow()
  if (!data) return null
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button
          size="icon-xs"
          variant="ghost"
          aria-label="About the market readings"
          className="-my-1 shrink-0"
        >
          <Info aria-hidden />
        </Button>
      </PopoverTrigger>
      <PopoverContent
        aria-label="About the market readings"
        className="flex w-64 max-w-[90vw] flex-col gap-1.5 p-2 text-xs"
      >
        <p>
          Accounts long for each account short, BTCUSDT perpetual on{' '}
          {SOURCE_NAMES[data.crowd.source]}. It counts accounts, not money.
        </p>
        <p>Deribit's BTC volatility index: how large moves are expected to be, not which way.</p>
      </PopoverContent>
    </Popover>
  )
}

/** Crowd positioning and implied volatility. */
export function MarketRows() {
  const { data, isError, now: serverNow } = useMarketNow()
  if (!data) {
    return isError ? (
      <p className="text-sm text-muted-foreground">Market readings are not available right now.</p>
    ) : (
      <div role="status" aria-label="Loading market readings" className="flex flex-col gap-1">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-5 w-full" />
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-5 w-full" />
      </div>
    )
  }
  const { crowd, volatility } = data
  const now = new Date(serverNow)
  const exchange = SOURCE_NAMES[crowd.source]
  return (
    <>
      <Row
        label={`BTC long/short accounts · ${exchange}`}
        reading={crowd}
        words={CROWD_WORDS}
        format={formatRatio}
        notes={readingNotes(
          crowd,
          exchange,
          now,
          ' An admin can choose the other source in Settings.',
        )}
      />
      <Row
        label="BTC implied volatility · Deribit"
        reading={volatility}
        words={VOLATILITY_WORDS}
        format={formatIndex}
        notes={readingNotes(volatility, 'Deribit', now)}
      />
    </>
  )
}
