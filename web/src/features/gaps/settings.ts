import { useAnalysisSettings, useUserSettings } from '@/features/settings/queries'
import { useInstruments } from '@/features/instruments/instruments'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import type { AnalysisSettings } from '@/lib/settings'

/** display.show_minor_gaps; false while loading or on error (the default). */
export function useShowMinorGaps(): boolean {
  return useUserSettings().data?.display.show_minor_gaps ?? false
}

export interface GapMarkets {
  /** CME continuous keys whose symbol is in gaps.markets. */
  cme: string[]
  /** The FVG instruments: data.wave_series_btc and data.plan_instrument. */
  fvg: string[]
  fvgTimeframes: Timeframe[]
}

const FALLBACK_FVG_TFS: Timeframe[] = ['15m', '1h', '4h', '1d']

/** Pure part of useGapMarkets, for tests. Without settings it falls back to the defaults. */
export function gapMarketsFor(
  instruments: readonly Instrument[],
  settings: Pick<AnalysisSettings, 'gaps' | 'data'> | undefined,
): GapMarkets {
  const continuous = instruments.filter((i) => i.venue === 'cme' && i.kind === 'continuous')
  const symbols = settings?.gaps.markets
  const cme = (
    symbols
      ? continuous.filter((i) => symbols.includes(i.symbol))
      : continuous.filter((i) => i.symbol !== 'MBT' && i.symbol !== 'MET')
  ).map((i) => i.key)
  const wanted = settings ? [settings.data.wave_series_btc, settings.data.plan_instrument] : []
  const fvg = wanted.length
    ? [...new Set(wanted)].filter((k) => instruments.some((i) => i.key === k))
    : instruments
        .filter((i) => i.venue !== 'cme' && (i.kind === 'spot' || i.kind === 'perp'))
        .map((i) => i.key)
  const fvgTimeframes = settings
    ? settings.gaps.fvg_timeframes.filter((tf): tf is Timeframe => tf !== '1m')
    : FALLBACK_FVG_TFS
  return { cme, fvg, fvgTimeframes }
}

export function useGapMarkets(): GapMarkets {
  const instruments = useInstruments().data ?? []
  return gapMarketsFor(instruments, useAnalysisSettings().data)
}
