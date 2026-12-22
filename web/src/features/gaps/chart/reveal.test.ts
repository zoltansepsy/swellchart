import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import { fakeChart } from '@/features/gaps/chart/fakes'
import type { Band } from '@/features/gaps/chart/model'
import { revealBand } from '@/features/gaps/chart/reveal'

const band = (hours: number): Band => ({
  id: 'gap:1',
  gapId: 1,
  from: (hours * 3600) as UTCTimestamp,
  to: null,
  low: 1,
  high: 2,
  target: 1,
  fillPct: 0,
  direction: 'up',
  status: 'open',
  style: 'open',
  label: '',
  shortLabel: '',
  approximate: false,
})

describe('revealBand', () => {
  it('leaves a band that is in view alone, but turns autoscale back on', () => {
    const f = fakeChart({ range: { from: 20, to: 80 } })
    expect(revealBand(f.chart as never, f.series as never, band(50))).toBe('shown')
    expect(f.calls.setRange).toEqual([])
    expect(f.priceScale.setAutoScale).toHaveBeenCalledWith(true)
  })

  it('scrolls so the band sits a quarter from the left', () => {
    const f = fakeChart({ range: { from: 60, to: 100 } })
    expect(revealBand(f.chart as never, f.series as never, band(30))).toBe('scrolled')
    // 40 bars visible, the gap at bar 30 a quarter from the left: the right edge at 30 + 30; the last bar is 99.
    expect(f.calls.scroll).toEqual([-39])
    expect(f.calls.setRange).toEqual([])
  })

  it('goes to the left edge for a band older than the loaded bars', () => {
    const f = fakeChart({
      range: { from: 60, to: 100 },
      times: Array.from({ length: 100 }, (_, i) => (i + 10) * 3600),
    })
    expect(revealBand(f.chart as never, f.series as never, band(2))).toBe('older')
    // Bar 0 at the left edge of 40 bars: right edge 40, the last bar 99.
    expect(f.calls.scroll).toEqual([-59])
    expect(f.calls.setRange).toEqual([])
  })

  it('leaves the view alone for an older band when no page can be loaded', () => {
    const f = fakeChart({
      range: { from: 60, to: 100 },
      times: Array.from({ length: 100 }, (_, i) => (i + 10) * 3600),
    })
    expect(revealBand(f.chart as never, f.series as never, band(2), false)).toBe('unreachable')
    expect(f.calls.setRange).toEqual([])
  })
})
