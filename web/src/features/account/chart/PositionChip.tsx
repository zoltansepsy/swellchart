import { Wallet } from 'lucide-react'

import { sizeText, stampText } from '@/features/account/text'
import { decimalsFor } from '@/features/gaps/format'
import { baseSymbol } from '@/features/gaps/chart/markets'
import { useInstruments } from '@/features/instruments/instruments'
import { formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'
import { useDrawnPositions } from './useDrawn'

/**
 * On another chart of a position's coin (spot, CME): that it is open, and the way to its chart. No
 * lines there: a wick on another market does not mean that the stop was hit.
 */
export function PositionChip({ instrument }: { instrument: Instrument }) {
  const drawn = useDrawnPositions()
  const instruments = useInstruments().data
  if (!drawn) return null
  const coin = baseSymbol(instrument.symbol)
  // Drawn here already, or of another coin.
  if (drawn.positions.some((p) => p.instrument === instrument.key)) return null
  const found = drawn.positions.filter((p) => baseSymbol(p.instrument.split('@')[0]!) === coin)
  const first = found[0]
  if (!first) return null
  const age = drawn.asOf === null ? '' : ` · as of ${stampText(drawn.asOf)}`
  const what =
    found.length > 1
      ? `${found.length} positions`
      : `${first.side} ${sizeText(first.qty, first.symbol)} @ ${formatPrice(first.entry_price, decimalsFor(first.instrument, instruments ?? []))}`
  const text = `Bybit perpetual: ${what}${age}`
  return (
    <button
      type="button"
      aria-label={`${text}. Show it on its chart`}
      onClick={() => useUi.getState().setInstrument(first.instrument)}
      className="price inline-flex min-h-6 max-w-full items-center gap-1 self-start rounded-md border px-2 text-left text-xs hover:bg-accent/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <Wallet aria-hidden className="size-3 shrink-0" />
      {text}
    </button>
  )
}
