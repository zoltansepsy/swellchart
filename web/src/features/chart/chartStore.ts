import { createStore, type StoreApi } from 'zustand/vanilla'

import type { Bar } from '@/features/chart/candles'
import type { SummaryStats } from '@/features/chart/summary'

export interface Snapshot {
  index: number
  bar: Bar
  prevClose: number | null
  rsi: number | null
  macd: { macd: number; signal: number; hist: number } | null
}

export interface ChartState {
  /** The series the data on the chart belongs to (`instrument|timeframe`). */
  dataKey: string | null
  /** The newest bar. */
  latest: Snapshot | null
  /** The bar under the crosshair, or null when there is none. */
  crosshair: Snapshot | null
  /** The price under the crosshair when it is in the price pane. */
  crosshairPrice: number | null
  stats: SummaryStats | null
  /** The first data, the colours and the font are in. */
  ready: boolean
  /** The overlay object under the pointer (a primitive's hit-test id) and where, in pane pixels. */
  hovered: { id: string; x: number; y: number } | null
}

/** One store per chart (several charts can coexist, e.g. the 2×2 grid). */
export function createChartStore(): StoreApi<ChartState> {
  return createStore<ChartState>(() => ({
    dataKey: null,
    latest: null,
    crosshair: null,
    crosshairPrice: null,
    stats: null,
    ready: false,
    hovered: null,
  }))
}
