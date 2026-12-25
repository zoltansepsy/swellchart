import { Skeleton } from '@/components/ui/skeleton'
import { useMarketContext } from '@/features/context/api'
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
  help,
  reading,
  words,
  format,
  notes,
}: {
  label: string
  help: string
  reading: MarketReading<Word>
  words: Record<Word, string>
  format: (value: number) => string
  notes: string[]
}) {
  return (
    <div role="group" aria-label={label} className="flex flex-col gap-0.5">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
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
        <HistoryLine history={reading.history} mean={reading.mean} format={format} />
      )}
      {notes.map((note) => (
        <p key={note} className="text-xs">
          {note}
        </p>
      ))}
      <p className="text-xs text-muted-foreground">{help}</p>
    </div>
  )
}

/** Crowd positioning and implied volatility. */
export function MarketRows() {
  const { data, isError } = useMarketContext()
  if (!data) {
    return isError ? (
      <p className="text-sm text-muted-foreground">Market readings are not available right now.</p>
    ) : (
      <div role="status" aria-label="Loading market readings" className="flex flex-col gap-1">
        <Skeleton className="h-4 w-28" />
        <Skeleton className="h-5 w-32" />
        <Skeleton className="h-5 w-full" />
      </div>
    )
  }
  const { crowd, volatility } = data
  const now = new Date(data.as_of)
  const exchange = SOURCE_NAMES[crowd.source]
  return (
    <>
      <Row
        label="Long/short accounts"
        help={`Accounts long for each account short, BTCUSDT perpetual on ${exchange}. It counts accounts, not money.`}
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
        label="Implied volatility"
        help="Deribit's BTC volatility index: how large moves are expected to be, not which way."
        reading={volatility}
        words={VOLATILITY_WORDS}
        format={formatIndex}
        notes={readingNotes(volatility, 'Deribit', now)}
      />
    </>
  )
}
