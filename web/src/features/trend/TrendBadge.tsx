import { Gauge } from 'lucide-react'

import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { baseSymbol } from '@/features/gaps/chart/markets'
import { useTrendFilter } from '@/features/trend/api'
import { badgeText, explanation, limitText, utcDay } from '@/features/trend/text'
import type { Instrument } from '@/lib/market'
import type { TrendFilter, TrendState } from '@/lib/trendFilter'
import { cn } from '@/lib/utils'

const TITLE = 'Trend filter: risk control for longs'

function Facts({ data, state }: { data: TrendFilter; state: TrendState }) {
  const rows = [
    ['Above earlier closes', `${state.votes_up} of ${data.look_back_days.length}`],
    ['Volatility', `${limitText(state.volatility)} a year`],
    ['Size limit', limitText(state.size_limit)],
  ]
  return (
    <div className="flex flex-col gap-1">
      <ul className="price">
        {rows.map(([label, value]) => (
          <li key={label}>
            {label}: {value}
          </li>
        ))}
        <li>From the daily close of {utcDay(state.known_at)} 00:00 UTC</li>
      </ul>
      {data.stale && <p className="text-warning">The newest daily candle has not arrived yet.</p>}
    </div>
  )
}

/** The filter's state as a chip; tap or click for what it is. Nothing without an answer. */
export function TrendBadge() {
  const { data, isError } = useTrendFilter()
  if (!data) return null
  const { state } = data
  const text = badgeText(data)
  // A failed refresh leaves the last answer, which may no longer be the current one.
  const asOf = state && (data.stale || isError) ? ` · as of ${utcDay(state.known_at)}` : ''
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          title={TITLE}
          className={cn(
            'inline-flex min-h-6 max-w-full items-center gap-1 self-start rounded-md border px-2 text-left text-xs hover:bg-accent/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
            !state && 'text-muted-foreground',
          )}
        >
          <Gauge aria-hidden className="size-3 shrink-0" />
          <span>
            {text}
            {asOf && <span className="text-warning">{asOf}</span>}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" aria-label={TITLE} className="w-96 max-w-[90vw] text-xs">
        <p className="font-medium">{TITLE}</p>
        {explanation(data).map((paragraph) => (
          <p key={paragraph} className="text-muted-foreground">
            {paragraph}
          </p>
        ))}
        {state ? (
          <Facts data={data} state={state} />
        ) : (
          <p>It needs {data.needed_candles} daily candles.</p>
        )}
      </PopoverContent>
    </Popover>
  )
}

/** The badge in a chart's legend, on Bitcoin charts only. */
export function ChartTrendBadge({ instrument }: { instrument: Instrument }) {
  return baseSymbol(instrument.symbol) === 'BTC' ? <TrendBadge /> : null
}
