import { ChartLine } from 'lucide-react'
import { useState } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { Hint } from '@/components/Hint'
import { QueryStates } from '@/components/QueryStates'
import { ListSkeleton } from '@/components/Skeletons'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { label } from '@/features/help/terms'
import { useMarketCap, type CapTimeframe, type MarketCap } from '@/features/marketCap/api'
import { CapLine } from '@/features/marketCap/CapLine'
import { runs, type View } from '@/features/marketCap/series'
import { formatClock } from '@/lib/format'
import { TIMEFRAMES } from '@/stores/ui'

const VIEWS: Record<View, string> = { total: 'Total', 'without-btc': 'Without Bitcoin' }

const since = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' })

/** Why the line is not up to date, or null when it is. */
function trouble(data: MarketCap): string | null {
  const at = data.not_updating_since ? formatClock(data.not_updating_since) : null
  if (data.state === 'not_updating') {
    return at ? `Not updating since ${at}.` : 'Not updating: the source cannot be read.'
  }
  if (data.state === 'off') {
    return at
      ? `Collecting is switched off. The newest sample is of ${at}.`
      : 'Collecting is switched off.'
  }
  return null
}

function Choice<T extends string>({
  name,
  value,
  options,
  onChange,
}: {
  name: string
  value: T
  options: readonly (readonly [T, string])[]
  onChange: (value: T) => void
}) {
  return (
    <ToggleGroup
      type="single"
      variant="outline"
      spacing={1}
      className="flex-wrap justify-start"
      aria-label={name}
      value={value}
      // Radix sends an empty value when the pressed item is pressed again.
      onValueChange={(v) => v && onChange(v as T)}
    >
      {options.map(([v, text]) => (
        <ToggleGroupItem key={v} value={v} className="max-md:h-10 max-md:min-w-10">
          {text}
        </ToggleGroupItem>
      ))}
    </ToggleGroup>
  )
}

/** The total crypto market cap: samples of a source. Context, never a signal. */
export function MarketCapScreen() {
  const [tf, setTf] = useState<CapTimeframe>('1d')
  const [view, setView] = useState<View>('total')
  const query = useMarketCap(tf)
  const data = query.data
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto flex max-w-3xl flex-col gap-4 p-4">
        <header className="flex flex-col gap-2">
          <div className="flex flex-wrap items-baseline gap-x-2">
            <h1 className="text-xl font-semibold">{label('market-cap')}</h1>
            <Hint term="market-cap" bare />
          </div>
          <p className="text-sm text-muted-foreground">
            Samples every 5 minutes
            {data?.collected_since && ` since ${since.format(new Date(data.collected_since))}`}. Not
            traded prices. Context, not a signal.
          </p>
          <p className="text-xs text-muted-foreground">
            Faulty samples of the source are left out.
            {data && (
              <>
                {' '}
                Data provided by{' '}
                <a
                  href={data.source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="rounded-sm underline underline-offset-2"
                >
                  {data.source_name}
                </a>
                .
              </>
            )}
          </p>
        </header>
        <div className="flex flex-wrap gap-3">
          <Choice
            name="What is counted"
            value={view}
            options={Object.entries(VIEWS) as [View, string][]}
            onChange={setView}
          />
          <Choice
            name={label('timeframe')}
            value={tf}
            options={TIMEFRAMES.map((t) => [t as CapTimeframe, t] as const)}
            onChange={setTf}
          />
        </div>
        <QueryStates
          query={query}
          label="market cap"
          skeleton={<ListSkeleton rows={5} label="market cap" />}
        >
          {(shown) => {
            const parts = runs(shown.periods, shown.tf, view)
            const problem = trouble(shown)
            return (
              <>
                {problem && (
                  <p role="status" className="text-sm text-warning">
                    {problem}
                  </p>
                )}
                {parts.length > 0 ? (
                  <CapLine
                    key={`${shown.tf} ${view}`}
                    parts={parts}
                    tf={shown.tf}
                    name={VIEWS[view]}
                  />
                ) : (
                  <EmptyState icon={ChartLine} title="No samples to show">
                    {shown.state === 'unavailable'
                      ? 'This server does not collect them yet.'
                      : shown.periods.length > 0
                        ? 'The source gave no share of Bitcoin for these samples.'
                        : 'The line appears after the first samples are collected.'}
                  </EmptyState>
                )}
              </>
            )
          }}
        </QueryStates>
      </div>
    </div>
  )
}
