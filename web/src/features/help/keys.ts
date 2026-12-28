/**
 * The keyboard list of the help panel, built from the keys the app really listens to. A new kind
 * of action does not type-check without its line here, and a test presses every key.
 */
import { KEY_BINDINGS } from '@/app/useShortcuts'
import type { ChartAction } from '@/features/chart/keyboard'
import { label } from '@/features/help/terms'
import { modKeyLabel } from '@/lib/platform'

export interface KeyLine {
  keys: string
  does: string
}

export const chartKeys: Record<ChartAction['type'], KeyLine> = {
  cursor: { keys: '← →', does: 'Move from candle to candle' },
  pan: { keys: 'Shift ← →', does: 'Scroll the chart' },
  zoom: { keys: '+ −', does: 'Zoom in and out' },
  home: { keys: 'Home', does: 'Go to the oldest candle loaded' },
  end: { keys: 'End', does: 'Go to the newest candle' },
  escape: { keys: 'Esc', does: 'Take the pointer off the chart' },
}

export function appKeys(): KeyLine[] {
  const { timeframes, cycle, overlays, help } = KEY_BINDINGS
  const overlay: Record<(typeof overlays)[keyof typeof overlays], string> = {
    gaps: 'CME gaps on or off',
    fvgs: `${label('fair-value-gap')}s on or off`,
  }
  return [
    {
      keys: `${timeframes[0]} to ${timeframes.at(-1)}`,
      does: `${label('timeframe')}: 15m, 1h, 4h, 1 day, 1 week`,
    },
    { keys: Object.keys(cycle).join(' '), does: 'The wave count before or after' },
    ...Object.entries(overlays).map(([key, what]) => ({
      keys: key.toUpperCase(),
      does: overlay[what],
    })),
    { keys: `${modKeyLabel()} K`, does: 'Search markets, screens and words' },
    { keys: help, does: 'Help' },
    { keys: 'Esc', does: 'Close what is open' },
  ]
}
