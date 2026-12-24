import type { Logical } from 'lightweight-charts'
import type { UTCTimestamp } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fakeChart } from '@/features/gaps/chart/fakes'
import { CME_LOOK, FVG_LOOK, GapBandPrimitive } from '@/features/gaps/chart/GapBandPrimitive'
import type { Band } from '@/features/gaps/chart/model'

function band(over: Partial<Band> = {}): Band {
  return {
    id: 'gap:1',
    gapId: 1,
    from: (10 * 3600) as UTCTimestamp,
    to: null,
    low: 100,
    high: 160,
    target: 100,
    fillPct: 0,
    direction: 'up',
    status: 'open',
    style: 'open',
    label: 'CME 14 Dec 2026 · 100.00 · 0%',
    shortLabel: 'CME 14 Dec · 0%',
    approximate: false,
    ...over,
  }
}

// What the primitive stored, for assertions.
interface Internals {
  rectCount: number
  labelCount: number
  fades: Map<string, number>
  rects: { band: Band; x1: number; x2: number; top: number; bottom: number }[]
}
const inside = (p: GapBandPrimitive) => p as unknown as Internals

function attach(
  look = CME_LOOK,
  chartOpts?: Parameters<typeof fakeChart>[0],
  timeToLogical?: (time: number) => Logical | null,
) {
  const fake = fakeChart(chartOpts)
  const p = new GapBandPrimitive(look, timeToLogical)
  p.attached(fake.param)
  return { p, fake }
}

beforeEach(() => {
  vi.stubGlobal(
    'requestAnimationFrame',
    vi.fn(() => 1),
  )
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
})
afterEach(() => vi.unstubAllGlobals())

describe('GapBandPrimitive', () => {
  it('does not redraw for equal bands', () => {
    const { p, fake } = attach()
    const bands = [band()]
    p.setBands(bands)
    expect(fake.requestUpdate).toHaveBeenCalledTimes(1)
    p.setBands(bands)
    p.setBands([band()])
    expect(fake.requestUpdate).toHaveBeenCalledTimes(1)
    p.setBands([band({ fillPct: 0.5, status: 'partial' })])
    expect(fake.requestUpdate).toHaveBeenCalledTimes(2)
  })

  it('requests an update only when the selection changes', () => {
    const { p, fake } = attach()
    p.setSelected('gap:1')
    p.setSelected('gap:1')
    expect(fake.requestUpdate).toHaveBeenCalledTimes(1)
    p.setSelected(null)
    expect(fake.requestUpdate).toHaveBeenCalledTimes(2)
  })

  it('fades a band that turns filled, but not under reduced motion', () => {
    const { p } = attach()
    p.setBands([band()])
    p.setBands([band({ status: 'filled', style: 'filled', to: (20 * 3600) as UTCTimestamp })])
    expect(inside(p).fades.has('gap:1')).toBe(true)

    const quiet = attach()
    vi.stubGlobal('matchMedia', () => ({ matches: true }))
    quiet.p.setBands([band()])
    quiet.p.setBands([band({ status: 'filled', style: 'filled' })])
    expect(inside(quiet.p).fades.size).toBe(0)
  })

  it('places a band and culls the ones off screen', () => {
    const { p } = attach()
    p.setBands([
      band({ id: 'gap:1' }),
      band({
        id: 'gap:2',
        gapId: 2,
        from: 0 as UTCTimestamp,
        to: (5 * 3600) as UTCTimestamp,
      }),
    ])
    // Zoom so that bars 50–100 are visible: gap 2 (bars 0–5) is off screen to the left.
    const fake = fakeChart({ range: { from: 50, to: 100 } })
    p.attached(fake.param)
    p.updateAllViews()
    expect(inside(p).rectCount).toBe(1)
    expect(inside(p).rects[0]!.band.id).toBe('gap:1')
  })

  it('culls bands above or below the visible prices', () => {
    const { p } = attach(CME_LOOK, { height: 500 })
    // y = 1000 − price: a price of 100 is at y 900, below a 500 px pane; 700 is at y 300.
    p.setBands([
      band({ id: 'gap:1', low: 100, high: 160 }),
      band({ id: 'gap:2', gapId: 2, low: 700, high: 760 }),
    ])
    p.updateAllViews()
    expect(inside(p).rectCount).toBe(1)
    expect(inside(p).rects[0]!.band.id).toBe('gap:2')
  })

  it('does not recompute when nothing it depends on changed, and does when it did', () => {
    const { p, fake } = attach()
    p.setBands([band()])
    const spy = vi.spyOn(fake.timeScale, 'timeToIndex')
    p.updateAllViews()
    const first = spy.mock.calls.length
    expect(first).toBeGreaterThan(0)
    p.updateAllViews()
    p.updateAllViews()
    expect(spy.mock.calls.length).toBe(first)
    fake.setRange({ from: 10, to: 90 })
    p.updateAllViews()
    expect(spy.mock.calls.length).toBeGreaterThan(first)
    const second = spy.mock.calls.length
    p.setSelected('gap:1')
    p.updateAllViews()
    expect(spy.mock.calls.length).toBeGreaterThan(second)
  })

  it('places a gap that formed before the first loaded bar by extrapolation, not at the first bar', () => {
    const times = Array.from({ length: 100 }, (_, i) => (i + 20) * 3600)
    // The chart's shared mapping (ChartController.timeToLogical) is extrapolating: bar k is logical k - 20.
    const { p, fake } = attach(
      CME_LOOK,
      { times, range: { from: 0, to: 100 } },
      (t) => (t / 3600 - 20) as Logical,
    )
    p.setBands([band({ from: (10 * 3600) as UTCTimestamp, to: (15 * 3600) as UTCTimestamp })])
    p.updateAllViews()
    const r = inside(p).rects[0]!
    // Bars 10 and 15 are logical −10 and −5: both left of the pane, so the band is culled, not a sliver at 0.
    expect(inside(p).rectCount).toBe(0)
    expect(r).toBeUndefined()
    fake.setRange({ from: -20, to: 80 })
    p.setBands([
      band({ from: (10 * 3600) as UTCTimestamp, to: (15 * 3600) as UTCTimestamp, label: 'x' }),
    ])
    p.updateAllViews()
    const placed = inside(p).rects[0]!
    expect(placed.x2 - placed.x1).toBeCloseTo(40, 0)
  })

  it('uses the short label when the full one does not fit, then the right edge', () => {
    const labelOf = (p: GapBandPrimitive) =>
      (inside(p) as unknown as { labels: { text: string; x: number; w: number }[] }).labels[0]!
    // 800 px for 100 bars: the band starts at bar 10 (x 80). The full label is about 230 px.
    const room = attach()
    room.p.setBands([band()])
    room.p.updateAllViews()
    expect(labelOf(room.p).text).toBe('CME 14 Dec 2026 · 100.00 · 0%')
    // A band that starts at bar 95 (x 760): neither fits to its right; the short one sits at the edge.
    const tight = attach()
    tight.p.setBands([band({ from: (95 * 3600) as UTCTimestamp })])
    tight.p.updateAllViews()
    const l = labelOf(tight.p)
    expect(l.text).toBe('CME 14 Dec · 0%')
    expect(l.x + l.w).toBeLessThanOrEqual(800 - 6 + 0.001)
    // Starts at bar 60 (x 480): the full one does not fit (480 + 6 + 230 < 794 does), so it does.
    const mid = attach()
    mid.p.setBands([band({ from: (75 * 3600) as UTCTimestamp })])
    mid.p.updateAllViews()
    expect(labelOf(mid.p).text).toBe('CME 14 Dec · 0%')
  })

  it('always draws the selected band, even zoomed out where FVGs are hidden', () => {
    const { p } = attach(FVG_LOOK, { range: { from: 0, to: 800 } })
    p.setBands([band({ id: 'fvg:1', gapId: 1 }), band({ id: 'fvg:2', gapId: 2 })])
    p.updateAllViews()
    expect(inside(p).rectCount).toBe(0)
    p.setSelected('fvg:2')
    p.updateAllViews()
    expect(inside(p).rectCount).toBe(1)
    expect(inside(p).rects[0]!.band.id).toBe('fvg:2')
    expect(p.autoscaleInfo()).toEqual({ priceRange: { minValue: 100, maxValue: 160 } })
  })

  it('hides FVGs below 3 px a bar', () => {
    const { p, fake } = attach(FVG_LOOK, { width: 800, range: { from: 0, to: 400 } })
    p.setBands([band({ id: 'fvg:1' })])
    p.updateAllViews()
    expect(inside(p).rectCount).toBe(0)
    fake.setRange({ from: 0, to: 100 })
    p.updateAllViews()
    expect(inside(p).rectCount).toBe(1)
  })

  it('hit-tests the label first, then the band', () => {
    const { p } = attach()
    p.setBands([band()])
    p.updateAllViews()
    const r = inside(p).rects[0]!
    // A point in the band, away from the label at its target edge.
    const hit = p.hitTest(r.x2 - 5, r.top + 1)
    expect(hit).toMatchObject({ externalId: 'gap:1', zOrder: 'bottom' })
    const onLabel = p.hitTest(r.x1 + 10, r.bottom - 8)
    expect(onLabel).toMatchObject({ externalId: 'gap:1', zOrder: 'top', hitTestPriority: 1 })
    expect(p.hitTest(-50, -50)).toBeNull()
  })

  it('autoscale covers only the selected band', () => {
    const { p } = attach()
    p.setBands([band(), band({ id: 'gap:2', gapId: 2, low: 10, high: 20, target: 10 })])
    expect(p.autoscaleInfo()).toBeNull()
    p.setSelected('gap:2')
    expect(p.autoscaleInfo()).toEqual({ priceRange: { minValue: 10, maxValue: 20 } })
    p.setSelected('missing')
    expect(p.autoscaleInfo()).toBeNull()
  })

  it('returns the same pane views every time', () => {
    const { p } = attach()
    expect(p.paneViews()).toBe(p.paneViews())
    expect(p.paneViews().map((v) => v.zOrder())).toEqual(['bottom', 'top'])
  })

  it('drops labels that would overlap, keeping the open band over a filled one', () => {
    const { p } = attach()
    p.setBands([
      band({ id: 'gap:1', gapId: 1 }),
      band({
        id: 'gap:2',
        gapId: 2,
        status: 'filled',
        style: 'filled',
        to: (60 * 3600) as UTCTimestamp,
      }),
    ])
    p.updateAllViews()
    const placed = (p as unknown as { labels: { band: Band }[]; labelCount: number }).labels.slice(
      0,
      inside(p).labelCount,
    )
    expect(placed.map((l) => l.band.id)).toEqual(['gap:1'])
  })
})

describe('GapBandPrimitive under a finger', () => {
  it('reaches a band and its label 16 px off and no further', () => {
    const { p } = attach()
    p.setBands([band()])
    p.updateAllViews()
    const rect = inside(p).rects[0]!
    const at = (x: number, y: number) => p.hitTest(x, y, 16)
    const x = rect.x2 - 1
    expect(at(x, rect.top)).toMatchObject({ externalId: 'gap:1', distance: 0 })
    expect(at(x, rect.top - 16)?.externalId).toBe('gap:1')
    expect(at(x, rect.top - 17)).toBeNull()
    const label = (p as unknown as { labels: { x: number; y: number; h: number }[] }).labels[0]!
    const under = at(label.x + 1, label.y)
    expect(under).toMatchObject({ zOrder: 'top', distance: 0 })
    // Left of the label and of the band, which both begin further right.
    const left = Math.min(label.x, rect.x1)
    expect(at(left - 16, label.y)?.externalId).toBe('gap:1')
    expect(at(left - 17, label.y)).toBeNull()
    expect(at(label.x - 6, label.y - label.h)).not.toBeNull()
  })

  it('reaches a label that stands outside its band', () => {
    const { p } = attach()
    // Too low for its label: it sits under the band.
    p.setBands([band({ low: 100, high: 110 })])
    p.updateAllViews()
    const rect = inside(p).rects[0]!
    const label = (p as unknown as { labels: { x: number; y: number; h: number }[] }).labels[0]!
    const bottom = label.y + label.h / 2
    expect(bottom).toBeGreaterThan(rect.bottom)
    expect(p.hitTest(label.x + 1, bottom + 16, 16)?.externalId).toBe('gap:1')
    expect(p.hitTest(label.x + 1, bottom + 17, 16)).toBeNull()
  })
})
