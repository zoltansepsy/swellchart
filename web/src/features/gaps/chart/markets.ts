import type { Instrument } from '@/lib/market'

/** Strips a quote currency: BTCUSDT → BTC, BTCUSD → BTC. */
export function baseSymbol(symbol: string): string {
  return symbol.replace(/(USDT|USDC|BUSD|USD)$/, '')
}

/**
 * Which gaps a chart shows. A CME continuous chart: its own, at CME prices. A spot or perpetual
 * chart: the CME continuous instrument of the same base symbol (BTCUSDT → BTC), at the
 * basis-adjusted level, so approximate. Anything else: none.
 */
export function gapMarketFor(
  chart: Instrument,
  all: readonly Instrument[],
): { key: string; approximate: boolean } | null {
  if (chart.venue === 'cme' && chart.kind === 'continuous') {
    return { key: chart.key, approximate: false }
  }
  if (chart.kind !== 'spot' && chart.kind !== 'perp') return null
  const base = baseSymbol(chart.symbol)
  const cme = all.find((i) => i.venue === 'cme' && i.kind === 'continuous' && i.symbol === base)
  return cme ? { key: cme.key, approximate: true } : null
}
