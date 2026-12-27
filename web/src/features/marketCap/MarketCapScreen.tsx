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
import { dayName, fullStamp, runs, stamp, type View } from '@/features/marketCap/series'
import { cn } from '@/lib/utils'
import { TIMEFRAMES } from '@/stores/ui'

const VIEWS: Record<View, string> = { total: 'Total', 'without-btc': 'Without Bitcoin' }

/** Why the line is not up to date: nothing when it is. */
function troubles(data: MarketCap): string[] {
  const at = data.not_updating_since ? fullStamp(Date.parse(data.not_updating_since)) : null
  const out: string[] = []
  if (data.state === 'not_updating') {
    out.push(at ? `Not updating since ${at}.` : 'Not updating: the source cannot be read.')
  }
  if (data.state === 'off') {
    out.push(
      at
        ? `Collecting is switched off. The newest sample is of ${at}.`
        : 'Collecting is switched off.',
    )
  }
  if (data.shown_until) {
    out.push(
      `The newest samples look wrong and are not shown. Last one shown: ${stamp(Date.parse(data.shown_until))}.`,
    )
  }
  return out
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
          {/* The ? stays behind the title's last word, also where the title wraps. */}
          <div className="relative">
            <h1 className="inline pr-6 text-xl font-semibold">{label('market-cap')}</h1>
            <Hint term="market-cap" bare flow className="[&>button]:mt-1.5" />
          </div>
          <p className="text-sm text-muted-foreground">
            Samples every 5 minutes
            {data?.collected_since && ` since ${dayName(Date.parse(data.collected_since))}`}. Not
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
        <p className="text-xs text-muted-foreground">
          Newest 1,000 periods. 1w shows everything since 2017.
        </p>
        {query.isPlaceholderData && (
          <p role="status" className="text-sm">
            Loading {tf}
          </p>
        )}
        {query.isError && data && (
          <p role="status" className="text-sm text-warning">
            Could not refresh, as of {fullStamp(Date.parse(data.as_of))}.
          </p>
        )}
        <QueryStates
          query={query}
          label="market cap"
          skeleton={<ListSkeleton rows={5} label="market cap" />}
        >
          {(shown) => {
            const parts = runs(shown.periods, shown.tf, view)
            return (
              // The line of the period chosen before is dimmed until the new one is here.
              <div className={cn('flex flex-col gap-4', query.isPlaceholderData && 'opacity-50')}>
                {troubles(shown).map((problem) => (
                  <p key={problem} role="status" className="text-sm text-warning">
                    {problem}
                  </p>
                ))}
                {parts.length > 0 ? (
                  <CapLine
                    key={`${shown.tf} ${view}`}
                    parts={parts}
                    tf={shown.tf}
                    name={VIEWS[view]}
                    asOf={Date.parse(shown.as_of)}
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
              </div>
            )
          }}
        </QueryStates>
      </div>
    </div>
  )
}
