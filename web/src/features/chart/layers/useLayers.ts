import { useAccountConnected } from '@/features/account/queries'
import { label, type TermKey } from '@/features/help/terms'
import { isBitcoin } from '@/features/instruments/instruments'
import { useUi } from '@/stores/ui'

export interface Layer {
  term: TermKey
  name: string
  on: boolean
  toggle: () => void
  /** The key that switches it. */
  key?: 'G' | 'F'
  /** Looks like the thing on the chart: classes of a 28 x 16 px box. */
  sample: string | null
}

/**
 * The layers of the chart on screen, as the Layers menu lists them: what another coin's market does
 * not have is not offered for it, and positions only with a connected Bybit account. The log scale
 * is a switch of the menu and not a layer, so the count leaves it out.
 */
export function useLayers() {
  const ui = useUi()
  const connected = useAccountConnected()
  const bitcoin = ui.instrument === null || isBitcoin(ui.instrument)
  const line = 'h-0 self-center border-t-2'
  const area = 'border'
  const layers: Layer[] = [
    {
      term: 'cme-gap',
      name: `${label('cme-gap')}s`,
      on: ui.showGaps,
      toggle: ui.toggleGaps,
      key: 'G',
      sample: `${area} border-gap-cme bg-gap-cme/30`,
    },
    ...(bitcoin
      ? [
          {
            term: 'fair-value-gap' as const,
            name: `${label('fair-value-gap')}s`,
            on: ui.showFvgs,
            toggle: ui.toggleFvgs,
            key: 'F' as const,
            sample: `${area} border-gap-fvg bg-gap-fvg/30`,
          },
          {
            term: 'wave-count' as const,
            name: `${label('wave-count')}s`,
            on: ui.showScenarios,
            toggle: ui.toggleScenarios,
            sample: `${line} border-scenario-1`,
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
            sample: 'border-y-2 border-t-bull border-b-invalidation border-b-2 border-dotted',
          },
        ]
      : []),
    {
      term: 'road-map',
      name: label('road-map'),
      on: ui.showRoadMap,
      toggle: ui.toggleRoadMap,
      sample: `${area} border-dashed border-primary`,
    },
    ...(bitcoin
      ? [
          {
            term: 'trend-filter' as const,
            name: label('trend-filter'),
            on: ui.showTrendFilter,
            toggle: ui.toggleTrendFilter,
            sample: 'h-1 self-end rounded-xs bg-primary',
          },
        ]
      : []),
    {
      term: 'release',
      name: `${label('release')}s`,
      on: ui.showReleases,
      toggle: ui.toggleReleases,
      sample: 'w-0 justify-self-center border-l-2 border-dotted border-muted-foreground',
    },
    {
      term: 'news-mark',
      name: label('news-mark'),
      on: ui.showNews,
      toggle: ui.toggleNews,
      sample: 'size-4 justify-self-center rounded-full border-2 border-muted-foreground',
    },
  ]
  const logScale: Layer = {
    term: 'log-scale',
    name: label('log-scale'),
    on: ui.logScale,
    toggle: ui.toggleLogScale,
    sample: null,
  }
  const count = layers.filter((l) => l.on).length + (ui.pivotSensitivity === 'off' ? 0 : 1)
  return { layers, logScale, bitcoin, count }
}
