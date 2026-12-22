import { vi } from 'vitest'

/** A chart, time scale and series with just what the gap primitives call. Test code only. */
export function fakeChart(
  o: {
    width?: number
    range?: { from: number; to: number } | null
    /** Bar open times, index = position. */
    times?: number[]
    /** The pane's height in pixels. */
    height?: number
  } = {},
) {
  const width = o.width ?? 800
  const times = o.times ?? Array.from({ length: 100 }, (_, i) => i * 3600)
  let range = o.range === undefined ? { from: 0, to: 100 } : o.range
  const calls = {
    setRange: [] as { from: number; to: number }[],
    setTimeRange: [] as { from: number; to: number }[],
    scroll: [] as number[],
  }
  const timeScale = {
    width: () => width,
    getVisibleLogicalRange: () => range,
    setVisibleLogicalRange: (r: { from: number; to: number }) => {
      range = r
      calls.setRange.push(r)
    },
    timeToIndex: (t: number, extrapolate?: boolean) => {
      if (times.length === 0) return null
      if (t <= times[0]!) return extrapolate ? 0 : t === times[0] ? 0 : null
      const last = times.length - 1
      if (t >= times[last]!) return extrapolate ? last : t === times[last] ? last : null
      let lo = 0
      for (let i = 0; i < times.length; i++) if (times[i]! <= t) lo = i
      return lo
    },
    logicalToCoordinate: (i: number) => {
      const r = range ?? { from: 0, to: 100 }
      return ((i - r.from) / (r.to - r.from)) * width
    },
    scrollToPosition: (position: number) => {
      calls.scroll.push(position)
    },
    options: () => ({ barSpacing: 8 }),
    getVisibleRange: () =>
      range
        ? {
            from: times[Math.max(0, Math.min(times.length - 1, Math.round(range.from)))],
            to: times[Math.max(0, Math.min(times.length - 1, Math.round(range.to)))],
          }
        : null,
    setVisibleRange: (r: { from: number; to: number }) => {
      calls.setTimeRange.push(r)
    },
  }
  const priceScale = { setAutoScale: vi.fn() }
  const series = {
    priceToCoordinate: (p: number) => 1000 - p,
    dataByIndex: (i: number, dir?: number) => {
      let idx = i
      if (idx < 0 || idx >= times.length) {
        if (dir === 1 && idx < 0) idx = 0
        else if (dir === -1 && idx >= times.length) idx = times.length - 1
        else return null
      }
      return { time: times[idx] }
    },
    priceScale: () => priceScale,
    data: () => times.map((time) => ({ time })),
    getPane: () => ({ getHeight: () => o.height ?? 1000 }),
  }
  const chart = { timeScale: () => timeScale }
  const requestUpdate = vi.fn()
  return {
    chart,
    series,
    priceScale,
    timeScale,
    calls,
    requestUpdate,
    param: { chart, series, requestUpdate } as never,
    setRange: (r: { from: number; to: number } | null) => {
      range = r
    },
  }
}
