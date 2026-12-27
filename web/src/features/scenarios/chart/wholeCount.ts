/** "Show the whole count": what is asked for, and which part of the chart that is. */
import { create } from 'zustand'

import type { Bar } from '@/features/chart/candles'
import type { Scenario } from '@/lib/contract'

interface WholeCount {
  /** The count to show; a new `id` for every press, so that the same count can be asked again. */
  request: { scenario: Scenario; id: number } | null
  /** The chart has shown the request: it is not carried out again when the screen comes back. */
  done: boolean
  /** The log scale is on for this view only; the user's own setting is not touched. */
  logScale: boolean
  /** Older pages are being loaded for the request: the chart's own loading line gives way. */
  loading: boolean
  show: (scenario: Scenario) => void
  clear: () => void
}

let presses = 0

export const useWholeCount = create<WholeCount>()((set) => ({
  request: null,
  done: false,
  logScale: false,
  loading: false,
  show: (scenario) =>
    set({ request: { scenario, id: ++presses }, done: false, logScale: false, loading: false }),
  clear: () => set({ request: null, done: false, logScale: false, loading: false }),
}))

/** When the count's first wave begins, in seconds; null for a count without points. */
export function countStart(s: Scenario): number | null {
  const ts = s.waves[0]?.start.ts
  return ts ? Math.floor(Date.parse(ts) / 1000) : null
}

/** Bars this wide are the chart's usual zoom: a short count is not blown up beyond it. */
const USUAL_SPACING = 7

export interface Span {
  /** Logical indexes of the chart's time scale. */
  from: number
  to: number
  /** The screen is too narrow for all of it: the newest part is shown. */
  cut: boolean
}

/**
 * From a little before the count's first point to the newest bar, with room on the right for the
 * targets. `start` and `last` are logical indexes, `width` the plot's width in pixels,
 * `minSpacing` the narrowest a bar can be and `room` the pixels the price labels need right of
 * the newest bar, so that they do not cover the count's last waves.
 */
export function countSpan(
  start: number,
  last: number,
  width: number,
  minSpacing: number,
  room = 0,
): Span {
  const bars = Math.max(0, last - start)
  const first = start - Math.max(5, bars * 0.03)
  // In bars, at the spacing the whole span will have.
  const spacing = Math.min(USUAL_SPACING, (width - room) / (last - first))
  const clear = spacing > 0 ? room / spacing : 0
  const to = last + Math.max(10, bars * 0.12, clear)
  const most = width / minSpacing
  if (to - first > most) {
    // A narrow screen gives up room on the right before it gives up the first wave.
    const near = last + Math.max(10, room / minSpacing)
    if (near - first <= most) return { from: first, to: first + most, cut: false }
    return { from: to - most, to, cut: true }
  }
  return { from: Math.min(first, to - width / USUAL_SPACING), to, cut: false }
}

/** Above this ratio of highest to lowest price a linear scale draws the lower waves flat. */
export const LOG_RATIO = 5

/** Whether the prices from the count's start on, its points among them, need a log scale. */
export function needsLogScale(s: Scenario, bars: readonly Bar[]): boolean {
  const start = countStart(s)
  if (start === null) return false
  let low = Infinity
  let high = -Infinity
  const take = (a: number, b: number) => {
    low = Math.min(low, a)
    high = Math.max(high, b)
  }
  for (const bar of bars) if (bar.time >= start && !bar.spike) take(bar.low, bar.high)
  for (const wave of s.waves) {
    for (const { price } of [wave.start, wave.end]) if (price != null) take(price, price)
  }
  return low > 0 && high / low > LOG_RATIO
}
