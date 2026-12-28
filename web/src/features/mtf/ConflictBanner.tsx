import { AlertTriangle, Check } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import type { Conflict } from '@/lib/analysis'

interface ConflictBannerProps {
  conflicts: readonly Conflict[]
  analysed: boolean
  /** A market of another coin: there are no counts to switch on. */
  bitcoinOnly?: boolean
  /** Selects the conflict's higher-timeframe count. */
  onShow: (scenarioId: string) => void
}

const CANDLES: Record<string, string> = { '1d': '1 day', '1w': '1 week' }
const length = (tf: string) => CANDLES[tf] ?? tf
const title = (c: Conflict) => `${length(c.higher_timeframe)} and ${length(c.lower_timeframe)}`

/**
 * Whether the timeframes agree, in words (spec: Degrees and timeframes): the conflicts are never
 * hidden, and never shown by colour alone. A polite live region.
 */
export function ConflictBanner({ conflicts, analysed, bitcoinOnly, onShow }: ConflictBannerProps) {
  if (!analysed) {
    return (
      <p role="status" aria-live="polite" className="text-xs text-muted-foreground">
        {bitcoinOnly
          ? 'Wave counts are for Bitcoin only.'
          : 'No wave counts: they are switched off for this market.'}
      </p>
    )
  }
  if (conflicts.length === 0) {
    return (
      <p
        role="status"
        aria-live="polite"
        className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
      >
        <Check className="size-3.5" aria-hidden />
        Candle lengths agree
      </p>
    )
  }
  const [first, ...more] = conflicts as [Conflict, ...Conflict[]]
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-w-0 items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-2 py-1 text-xs"
    >
      <AlertTriangle className="size-3.5 shrink-0 text-warning" aria-hidden />
      <span className="shrink-0 font-medium text-foreground">
        {conflicts.length === 1
          ? 'Two candle lengths point different ways'
          : `${conflicts.length} pairs differ`}
      </span>
      <span className="min-w-0 truncate text-muted-foreground" title={first.summary}>
        {title(first)}: {first.summary}
      </span>
      <Button
        variant="outline"
        size="xs"
        className="shrink-0"
        aria-label={`Show where ${title(first)} differ`}
        onClick={() => onShow(first.higher_scenario_id)}
      >
        Show
      </Button>
      {more.length > 0 && (
        <Popover>
          <PopoverTrigger asChild>
            <Button variant="ghost" size="xs" className="shrink-0">
              +{more.length} more
            </Button>
          </PopoverTrigger>
          <PopoverContent align="end" className="w-96 max-w-[90vw]">
            <ul className="flex flex-col gap-3 text-xs">
              {conflicts.map((c) => (
                <li key={`${c.higher_scenario_id}-${c.lower_scenario_id}`} className="flex gap-2">
                  <span className="min-w-0 flex-1">
                    <span className="font-medium">{title(c)}</span>
                    <span className="block text-muted-foreground">{c.summary}</span>
                  </span>
                  <Button
                    variant="outline"
                    size="xs"
                    aria-label={`Show where ${title(c)} differ`}
                    onClick={() => onShow(c.higher_scenario_id)}
                  >
                    Show
                  </Button>
                </li>
              ))}
            </ul>
          </PopoverContent>
        </Popover>
      )}
    </div>
  )
}
