import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import {
  buildDrawing,
  describeObject,
  invalidationSide,
  liveEnds,
  nearestTarget,
  parseObjectId,
  summarySentence,
  toTime,
} from '@/features/scenarios/chart/drawing'
import type { Scenario } from '@/lib/contract'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })
const top5 = scenarios.slice(0, 5)
const first = scenarios[0]!

function withWaves(s: Scenario, direction: 'up' | 'down'): Scenario {
  const path = direction === 'up' ? [100, 120, 110, 140] : [100, 80, 90, 60]
  return {
    ...s,
    direction,
    waves: s.waves.map((w, i) => ({
      ...w,
      start: { ...w.start, price: path[i] },
      end: { ...w.end, price: path[i + 1] },
    })),
  }
}

describe('buildDrawing', () => {
  it('draws the ghosts first and the highlighted count last', () => {
    const d = buildDrawing(top5, top5[2]!)
    expect(d.counts).toHaveLength(5)
    expect(d.counts.map((c) => c.highlighted)).toEqual([false, false, false, false, true])
    expect(d.counts.at(-1)!.id).toBe(top5[2]!.scenario_id)
    expect(d.counts[0]!.tone).toBe('scenario-1')
    expect(d.counts.at(-1)!.tone).toBe('scenario-3')
  })

  it('takes the invalidation and targets only from the highlighted count', () => {
    const d = buildDrawing(top5, first)
    expect(d.invalidation).toMatchObject({
      id: `scn|${first.scenario_id}|inv`,
      price: first.invalidation.price,
    })
    expect(d.zones.map((z) => z.id)).toEqual(
      first.targets.map((_, i) => `scn|${first.scenario_id}|t${i}`),
    )
    expect(d.levels.map((l) => [l.text, l.rank])).toEqual([
      [expect.stringMatching(/^Invalid (below|above)$/), 5],
      ['Target 1', 9],
      ['Target 2', 13],
    ])
    expect(d.levels.every((l) => l.kind === 'count')).toBe(true)
    expect(d.zones[0]).toMatchObject({ tone: 'target', fillAlpha: 0.1, to: null })
  })

  it('has no levels without a highlighted count', () => {
    const d = buildDrawing(top5, null)
    expect(d.counts.every((c) => !c.highlighted)).toBe(true)
    expect(d.invalidation).toBeNull()
    expect(d.zones).toEqual([])
    expect(d.levels).toEqual([])
  })

  it.each([0, -26_820.57])('draws no invalidation at %d, and says why', (price) => {
    const s: Scenario = { ...first, invalidation: { ...first.invalidation, price } }
    const d = buildDrawing([s], s)
    expect(d.invalidation).toBeNull()
    expect(d.levels.map((l) => l.text)).toEqual(['Target 1', 'Target 2'])
    expect(d.zones).not.toEqual([])
    expect(summarySentence(s, 1, 2)).toContain('Invalidation: no level above zero.')
    expect(summarySentence(s, 1, 2)).not.toContain('26,820')
  })

  it('draws at most three targets and names the edge nearer the wave start', () => {
    const s: Scenario = {
      ...first,
      targets: [10, 20, 30, 40].map((n) => ({
        zone: [n + 2, n] as [number, number],
        basis: ['3 = 1.618 × 1'],
        strength: 0.5,
        confluence: [],
      })),
    }
    const d = buildDrawing([s], s)
    expect(d.zones).toHaveLength(3)
    expect(d.zones[0]).toMatchObject({ low: 10, high: 12 })
    const start = s.waves.at(-1)!.start.price!
    const expected = Math.abs(10 - start) <= Math.abs(12 - start) ? 10 : 12
    expect(d.levels.find((l) => l.text === 'Target 1')!.price).toBe(expected)
  })

  it('puts pills above rising waves and below falling ones', () => {
    const up = buildDrawing([withWaves(first, 'up')], null).counts[0]!
    expect(up.points.map((p) => p.side)).toEqual(['above', 'below', 'above'])
    const down = buildDrawing([withWaves(first, 'down')], null).counts[0]!
    expect(down.points.map((p) => p.side)).toEqual(['below', 'above', 'below'])
  })

  it('marks the provisional end and the wave in progress as hollow', () => {
    const c = buildDrawing([first], first).counts[0]!
    expect(c.points.map((p) => p.hollow)).toEqual([false, false, true])
    expect(c.live).toBe(2)
    expect(c.points[0]!.label).toBe('(1)')
    expect(c.points[0]!.plain).toBe('1')
    const done = {
      ...first,
      waves: first.waves.map((w) => ({
        ...w,
        confirmed: true,
        end: { ...w.end, provisional: false },
      })),
    }
    const d = buildDrawing([done], done).counts[0]!
    expect(d.live).toBeNull()
    expect(d.points.every((p) => !p.hollow)).toBe(true)
  })

  it('skips a count whose points are incomplete', () => {
    const broken: Scenario = {
      ...first,
      waves: [{ ...first.waves[0]!, end: { ts: null, price: null } }],
    }
    expect(buildDrawing([broken], broken).counts).toEqual([])
  })
})

describe('liveEnds', () => {
  it('extends the wave in progress only when the market went further', () => {
    const d = buildDrawing([first], first)
    const end = d.counts[0]!.points.at(-1)!
    const further = end.side === 'above' ? end.price + 50 : end.price - 50
    const nearer = end.side === 'above' ? end.price - 50 : end.price + 50
    const at = 5 as UTCTimestamp
    const calls: [number, string][] = []
    const more = liveEnds(d, (t, side) => {
      calls.push([t, side])
      return { time: at, price: further }
    })
    expect(more.get(first.scenario_id)).toEqual({ time: at, price: further })
    expect(calls[0]![1]).toBe(end.side === 'above' ? 'high' : 'low')
    expect(calls[0]![0]).toBe(end.time)
    expect(liveEnds(d, () => ({ time: at, price: nearer })).size).toBe(0)
    expect(liveEnds(d, () => null).size).toBe(0)
    expect(liveEnds(d, () => ({ time: at, price: end.price })).size).toBe(0)
  })
})

describe('liveEnds starts at the stored end', () => {
  it('ignores an extreme from before the stored end, as the engine does', () => {
    const d = buildDrawing([first], first)
    const end = d.counts[0]!.points.at(-1)!
    const wave = d.counts[0]!.points[d.counts[0]!.live! - 1]!
    const beyond = end.side === 'above' ? end.price + 500 : end.price - 500
    // A bar between the wave's start and the stored end went further than the stored end; the
    // candle series only reports it when asked from before the stored end.
    const extremeSince = (time: number) =>
      time <= wave.time ? { time: wave.time, price: beyond } : null
    expect(liveEnds(d, extremeSince).size).toBe(0)
  })
})

describe('object ids', () => {
  it('round-trips the ids the drawing makes', () => {
    const d = buildDrawing([first], first)
    expect(parseObjectId(d.invalidation!.id)).toEqual({
      scenarioId: first.scenario_id,
      part: 'inv',
    })
    expect(parseObjectId(d.zones[1]!.id)).toEqual({ scenarioId: first.scenario_id, part: 't1' })
    expect(parseObjectId(d.counts[0]!.points[2]!.id)).toEqual({
      scenarioId: first.scenario_id,
      part: 'w2',
    })
  })
  it('rejects other ids', () => {
    for (const id of [undefined, 42, 'gap-1', 'scn|x', 'scn||line', 'scn|x|nope', 'scn-inv'])
      expect(parseObjectId(id)).toBeNull()
  })
})

describe('levels of a complete count', () => {
  it('start where the last wave ended, not at the start of wave 1', () => {
    const done: Scenario = {
      ...first,
      waves: first.waves.map((w) => ({
        ...w,
        confirmed: true,
        end: { ...w.end, provisional: false },
      })),
    }
    const d = buildDrawing([done], done)
    const end = toTime(done.waves.at(-1)!.end.ts!)
    expect(d.invalidation!.from).toBe(end)
    expect(d.zones.every((z) => z.from === end)).toBe(true)
    expect(d.counts[0]!.live).toBeNull()
  })
  it('start at the wave in progress for a count still forming', () => {
    const d = buildDrawing([first], first)
    const live = first.waves.findIndex((w) => w.confirmed === false)
    expect(d.invalidation!.from).toBe(toTime(first.waves[live]!.start.ts!))
  })
  it('draw their target bands at every zoom (no minimum bar spacing)', () => {
    const d = buildDrawing([first], first)
    expect(d.zones.length).toBeGreaterThan(0)
    for (const z of d.zones) expect(z.minBarSpacing).toBeUndefined()
  })
})

describe('texts', () => {
  const D = (id: string) => describeObject(id, [first], 2)
  const price = expect.stringMatching(/^[\d,.]+$/)
  it('describes each part of a count', () => {
    expect(D(`scn|${first.scenario_id}|w2`)).toEqual(['Wave (3)', price, 'provisional'])
    expect(D(`scn|${first.scenario_id}|w0`)).toEqual(['Wave (1)', price])
    expect(D(`scn|${first.scenario_id}|line`)).toEqual([
      expect.stringMatching(/^Count 1 · Impulse (up|down)$/),
      expect.stringMatching(/^\d+%$/),
      'click to inspect',
    ])
    expect(D(`scn|${first.scenario_id}|inv`)).toEqual([
      expect.stringMatching(/^Invalid (below|above)$/),
      expect.stringMatching(/^Level [\d,.]+$/),
      expect.stringMatching(/^wave \(3\) (below|above) the end of wave \(2\)$/),
      'trade through',
    ])
    expect(D(`scn|${first.scenario_id}|t0`)).toEqual([
      'Target 1',
      expect.stringMatching(/^From [\d,.]+ to [\d,.]+$/),
      '(3) = 1.618 × (1)',
    ])
  })
  it('names the side of the invalidation level from the wave in progress', () => {
    const inv = first.invalidation.price
    const waves = (end: number) => first.waves.map((w) => ({ ...w, end: { ...w.end, price: end } }))
    expect(invalidationSide({ ...first, waves: waves(inv + 1) })).toBe('below')
    expect(invalidationSide({ ...first, waves: waves(inv - 1) })).toBe('above')
  })
  it('adds the distance from the last close to the invalidation and target cards', () => {
    const inv = first.invalidation.price
    const close = inv * 1.1
    const card = describeObject(`scn|${first.scenario_id}|inv`, [first], 2, close)!
    expect(card.at(-1)).toBe('−9.1% from the last close')
    const zone = first.targets[0]!.zone
    const lo = Math.min(...zone)
    const hi = Math.max(...zone)
    const below = describeObject(`scn|${first.scenario_id}|t0`, [first], 2, lo * 0.9)!
    expect(below.at(-1)).toMatch(/from the last close$/)
    // Inside the band there is no distance to give.
    const inside = describeObject(`scn|${first.scenario_id}|t0`, [first], 2, (lo + hi) / 2)!
    expect(inside.join()).not.toMatch(/from the last close/)
    // Without a last close, the plain card.
    expect(describeObject(`scn|${first.scenario_id}|inv`, [first], 2, null)!.join()).not.toMatch(
      /last close/,
    )
  })
  it('returns null for unknown ids', () => {
    expect(D('scn|other|line')).toBeNull()
    expect(D(`scn|${first.scenario_id}|w9`)).toBeNull()
    expect(D('gap')).toBeNull()
  })
  it('summarises the highlighted count with plain labels', () => {
    const text = summarySentence(first, 5, 2)!
    expect(text).toMatch(
      /^Wave count 1 of 5: impulse (up|down), wave 3 in progress, subwave 3 of 5\./,
    )
    expect(text).toMatch(/Invalidation [\d,.]+ \(trade through\)\./)
    expect(text).toMatch(/Target 1: from [\d,.]+ to [\d,.]+\./)
    expect(text).not.toMatch(/[()]\d|\(3\)/)
    expect(summarySentence(null, 5, 2)).toBeNull()
  })
  it('finds the nearest target and gives the edge the chart names, wherever the price is', () => {
    // Where the count's levels begin, from the drawing's own band.
    const origin = buildDrawing([first], first).zones[0]!.from
    const start = first.waves.find((w) => toTime(w.start.ts!) === origin)!.start.price!
    const up = (n: number) => start + n
    const s: Scenario = {
      ...first,
      targets: [
        { zone: [up(110), up(120)], basis: [], strength: 1, confluence: [] },
        { zone: [up(150), up(160)], basis: [], strength: 1, confluence: [] },
      ],
    }
    expect(nearestTarget(s, up(0))).toEqual({ price: up(110), label: 'Target 1' })
    expect(nearestTarget(s, up(140))).toEqual({ price: up(150), label: 'Target 2' })
    // Inside an area and past it, the same edge as the name on the chart.
    expect(nearestTarget(s, up(115))).toEqual({ price: up(110), label: 'Target 1' })
    const named = buildDrawing([s], s).levels.find((l) => l.id.endsWith('|t0'))!
    expect(nearestTarget(s, up(125))!.price).toBe(named.price)
    expect(nearestTarget({ ...s, targets: [] }, 1)).toBeNull()
    // A target price has been at is not the next one.
    expect(nearestTarget(s, up(115), new Set([0]))!.label).toBe('Target 2')
  })
  it('toTime reads an ISO string as seconds', () => {
    expect(toTime('2026-12-21T00:00:00Z')).toBe(1797811200)
  })
})
