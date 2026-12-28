/** Words shared by the backtest screens. Pure. */
import { inOrder } from '@/features/backtests/startForm'
import { listText } from '@/lib/backtests'
import type { Timeframe } from '@/lib/contract'

/** The unit of a result, never broken over two lines. */
export const TIMES_RISK = '×\u00a0risk'

/** A candle length as a button writes it: "15m", "4h", "1 day", "1 week". */
export const candleName = (tf: Timeframe) => (tf === '1d' ? '1 day' : tf === '1w' ? '1 week' : tf)

/** "1h, 4h, 1 day and 1 week". */
export const candleList = (tfs: readonly Timeframe[]) => listText(inOrder(tfs).map(candleName))
