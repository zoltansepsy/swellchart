import { useAccountConnected } from '@/features/account/queries'
import { gapMarketFor } from '@/features/gaps/chart/markets'
import { label, type TermKey } from '@/features/help/terms'
import { isBitcoin, useInstruments } from '@/features/instruments/instruments'
import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'
import { ROAD_TIMEFRAMES } from '@/features/roadmap/chart/layout'
import { useUi } from '@/stores/ui'

export interface Layer {
  term: TermKey
  name: string
  on: boolean
  toggle: () => void
  /** The key that switches it. */
  key?: 'G' | 'F'
  /** Whether the chart on screen can draw it, with its candle length and market. */
  draws: boolean
}

/**
 * The layers of the chart on screen, as the Layers menu lists them: what another coin's market does
 * not have is not offered for it, and positions only with a connected Bybit account. Every switch
 * stays, but the count takes only what can draw on this chart: the four charts and a replay draw
 * the wave counts alone, and several layers are not on every candle length or market. The log scale
 * is a switch of the menu and not a layer, so the count leaves it out.
 */
export function useLayers() {
  const ui = useUi()
  const connected = useAccountConnected()
  const instruments = useInstruments().data ?? []
  const instrument = instruments.find((i) => i.key === ui.instrument)
  const bitcoin = ui.instrument === null || isBitcoin(ui.instrument)
  const replay = useReplay(replayActiveFor(ui.instrument))
  const mode: 'live' | 'grid' | 'replay' = replay
    ? 'replay'
    : ui.chartLayout === 'grid' && ui.layoutMode === 'desktop'
      ? 'grid'
      : 'live'
  const live = mode === 'live'
  const tf = ui.timeframe
  const notWeekly = live && tf !== '1w'
  const layers: Layer[] = [
    {
      term: 'cme-gap',
      name: `${label('cme-gap')}s`,
      on: ui.showGaps,
      toggle: ui.toggleGaps,
      key: 'G',
      draws: live && (!instrument || gapMarketFor(instrument, instruments) !== null),
    },
    ...(bitcoin
      ? [
          {
            term: 'fair-value-gap' as const,
            name: `${label('fair-value-gap')}s`,
            on: ui.showFvgs,
            toggle: ui.toggleFvgs,
            key: 'F' as const,
            draws: notWeekly && instrument?.venue !== 'cme',
          },
          {
            term: 'wave-count' as const,
            name: `${label('wave-count')}s`,
            on: ui.showScenarios,
            toggle: ui.toggleScenarios,
            draws: true,
          },
        ]
      : []),
    ...(connected
      ? [
          {
            term: 'your-position' as const,
            name: label('your-position'),
            on: ui.showPositions,
            toggle: ui.togglePositions,
            draws:
              live && (!instrument || (instrument.venue === 'bybit' && instrument.kind === 'perp')),
          },
        ]
      : []),
    {
      term: 'road-map',
      name: label('road-map'),
      on: ui.showRoadMap,
      toggle: ui.toggleRoadMap,
      draws: live && ROAD_TIMEFRAMES.includes(tf),
    },
    ...(bitcoin
      ? [
          {
            term: 'trend-filter' as const,
            name: label('trend-filter'),
            on: ui.showTrendFilter,
            toggle: ui.toggleTrendFilter,
            draws: live && (tf === '1d' || tf === '1w'),
          },
        ]
      : []),
    {
      term: 'release',
      name: `${label('release')}s`,
      on: ui.showReleases,
      toggle: ui.toggleReleases,
      draws: notWeekly,
    },
    {
      term: 'news-mark',
      name: label('news-mark'),
      on: ui.showNews,
      toggle: ui.toggleNews,
      draws: notWeekly,
    },
    ...(bitcoin
      ? [
          {
            term: 'sudden-move' as const,
            name: `${label('sudden-move')}s`,
            on: ui.showMoves,
            toggle: ui.toggleMoves,
            draws: notWeekly,
          },
        ]
      : []),
  ]
  const logScale: Layer = {
    term: 'log-scale',
    name: label('log-scale'),
    on: ui.logScale,
    toggle: ui.toggleLogScale,
    draws: true,
  }
  const swing = live && ui.pivotSensitivity !== 'off'
  const count = layers.filter((l) => l.on && l.draws).length + (swing ? 1 : 0)
  return { layers, logScale, bitcoin, mode, count }
}
