/** What the rows say about older candles: that they are loading, or that they failed. */
import type { CandlesState } from '@/features/chart/useCandles'

export function olderState(candles: CandlesState): { older: string | null; retry?: () => void } {
  if (candles.loadingOlder) return { older: 'Loading older candles…' }
  if (candles.olderError !== null) {
    return { older: 'Older candles could not be loaded', retry: candles.retry }
  }
  return { older: null }
}
