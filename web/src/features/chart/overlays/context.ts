import type { IChartApi, ISeriesApi, UTCTimestamp } from 'lightweight-charts'
import { createContext } from 'react'
import type { StoreApi } from 'zustand/vanilla'

import type { ChartColors } from '@/features/chart/colors'
import type { ChartState } from '@/features/chart/chartStore'
import type { ChartController } from '@/features/chart/controller'
import type { PriceTagLayer } from '@/features/chart/overlays/priceTags'
import type { MarkSource } from '@/features/chart/overlays/marks'
import type { Registry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'
import type { Timeframe } from '@/lib/contract'

/** What an overlay can reach: the chart, its colours and the registries it adds to. */
export interface ChartContextValue {
  controller: ChartController
  chart: IChartApi
  candles: ISeriesApi<'Candlestick'>
  colors: ChartColors
  decimals: number
  timeframe: Timeframe
  store: StoreApi<ChartState>
  /** Keyed by `slot:owner`; the readout shows the nearest level of each slot. */
  readoutSlots: Registry<string, ReadoutEntry>
  summaryLines: Registry<string, string>
  /** What each layer says about its marks (`marks.ts`). */
  marks: Registry<string, MarkSource>
  tags: PriceTagLayer
  /** The x coordinate of a time, or null when it is off the scale. */
  timeToX(time: UTCTimestamp): number | null
}

export const ChartContext = createContext<ChartContextValue | null>(null)
