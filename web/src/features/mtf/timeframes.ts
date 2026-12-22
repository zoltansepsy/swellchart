import { TIMEFRAMES } from '@/stores/ui'
import type { Timeframe } from '@/lib/contract'

export const GRID_SIZE = 4

/**
 * The grid's four timeframes, highest first (the reading order: top left, top right, bottom left,
 * bottom right). The grid drops 15m, unless 15m is the main timeframe, which then drops 1w.
 */
export function gridTimeframes(main: Timeframe): Timeframe[] {
  return main === '15m' ? ['1d', '4h', '1h', '15m'] : ['1w', '1d', '4h', '1h']
}

/** The next timeframe up (`1`) or down (`-1`), or null past either end. */
export function adjacentTimeframe(tf: Timeframe, step: 1 | -1): Timeframe | null {
  const index = TIMEFRAMES.indexOf(tf)
  return TIMEFRAMES[index + step] ?? null
}
