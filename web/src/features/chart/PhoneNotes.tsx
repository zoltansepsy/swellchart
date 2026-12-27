/** What a phone shows under the price: the count's name, warnings, and the member's position. */
import { AlertTriangle } from 'lucide-react'
import type { ReactNode } from 'react'

import { closedBy, groupExits, result } from '@/features/account/chart/drawing'
import { useDrawnPositions, type Drawn } from '@/features/account/chart/useDrawn'
import type { ChartPosition } from '@/features/account/queries'
import { useChart } from '@/features/chart/overlays/hooks'
import { useContextWords } from '@/features/context/chart/useContextWords'
import { baseSymbol } from '@/features/gaps/chart/markets'
import { isBitcoin } from '@/features/instruments/instruments'
import { conflictPartners } from '@/features/mtf/conflicts'
import { useAnalysisSummary, usableAt } from '@/features/mtf/summary'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { countTitle } from '@/features/scenarios/format'
import { useTrendFilter } from '@/features/trend/api'
import { utcDay } from '@/features/trend/text'
import { formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'

export type PhoneNotesSlot = (
  priceWarnings: string[],
  /** A finger is on the chart: the candle's values stand where the count's name does. */
  reading: boolean,
  button: ReactNode,
) => ReactNode

/** The count's name, then beside the button the first warning in words and the others counted. */
export function NoteLines({
  count,
  warnings,
  button,
}: {
  count: string | null
  warnings: string[]
  button: ReactNode
}) {
  const [first, ...more] = warnings
  return (
    <>
      {count && <div>{count}</div>}
      <div className="flex items-center gap-2">
        {button}
        {first && (
          <div className="flex min-w-0 items-start gap-1">
            <AlertTriangle aria-hidden className="mt-0.5 size-3 shrink-0 text-warning" />
            <span>
              {first}
              {more.length > 0 &&
                ` · ${more.length} more ${more.length === 1 ? 'warning' : 'warnings'}`}
            </span>
          </div>
        )}
      </div>
    </>
  )
}

/** Stop, what it would lose, and liquidation, as the position's hover card figures them. */
function positionLine(p: ChartPosition, drawn: Drawn, decimals: number): string {
  const price = (v: number) => formatPrice(v, decimals)
  const stops = groupExits(p, 'stop', decimals)
  let stop = p.trailing ? 'no fixed stop' : 'no stop'
  if (stops.length > 0) {
    const closed = closedBy(stops, p.qty)
    const size = closed.reduce((sum, c) => sum + c.closes, 0)
    // What all the stops together close, at the average price they close it at.
    const at = stops.reduce((sum, s, n) => sum + s.price * closed[n]!.closes, 0) / size
    const lost = result(p, size, at)
    stop = `stop ${stops.map((s) => price(s.price)).join(' and ')}`
    if (!p.stop_covers_all) stop += ' for part only'
    if (lost) stop += `, about ${lost} if hit, before fees`
  }
  const cross = drawn.marginMode === 'cross' || drawn.marginMode === 'portfolio'
  const liq = p.liq_price === null ? null : `liquidation ${cross ? '≈ ' : ''}${price(p.liq_price)}`
  const old = drawn.asOf === null ? null : 'old figures'
  return [`Your ${p.side}: ${stop}`, liq, old].filter(Boolean).join(' · ')
}

interface PhoneNotesProps {
  instrument: Instrument
  scenarios: ChartScenarios
  showScenarios: boolean
  priceWarnings: string[]
  reading: boolean
  button: ReactNode
}

export function PhoneNotes({
  instrument,
  scenarios,
  showScenarios,
  priceWarnings,
  reading,
  button,
}: PhoneNotesProps) {
  const { decimals, timeframe } = useChart()
  const summaryQuery = useAnalysisSummary(instrument.key, {
    asOf: null,
    focus: null,
    focusTf: null,
    enabled: true,
  })
  const summary = usableAt(summaryQuery.data, null)
  const partners =
    showScenarios && summary ? [...new Set(conflictPartners(summary.conflicts, timeframe))] : []
  const { words, calendar } = useContextWords(instrument)
  const trend = useTrendFilter()
  const state = trend.data?.state
  const oldTrend =
    baseSymbol(instrument.symbol) === 'BTC' && state && (trend.data!.stale || trend.isError)
  const drawn = useDrawnPositions()
  const here = drawn?.positions.filter((p) => p.instrument === instrument.key) ?? []

  let count: string | null = null
  if (showScenarios) {
    if (scenarios.status === 'error') count = 'Wave counts unavailable'
    else if (scenarios.status === 'success')
      count = scenarios.highlighted
        ? countTitle(scenarios.highlighted)
        : isBitcoin(instrument.symbol)
          ? `No wave counts on ${timeframe}`
          : 'Wave counts are for Bitcoin only'
  }
  return (
    <>
      <NoteLines
        count={reading ? null : count}
        button={button}
        warnings={[
          ...priceWarnings,
          ...(partners.length > 0 ? [`Conflict with ${partners.join(' and ')}`] : []),
          ...words,
          ...(calendar ? [calendar] : []),
          ...(oldTrend ? [`Trend filter as of ${utcDay(state.known_at)}`] : []),
        ]}
      />
      {here.map((p) => (
        <div key={`${p.symbol}:${p.position_idx}`} className="price">
          {positionLine(p, drawn!, decimals)}
        </div>
      ))}
    </>
  )
}
