import { describe, expect, it } from 'vitest'

import type { ScenarioDetail } from '@/features/scenarios/api'
import {
  buildTimeline,
  describeChange,
  describeScenarioEvent,
} from '@/features/scenarios/evolution'
import { fixtureBars } from '@/test/candles'
import { fixtureDetail, fixtureScenarios, fixtureTerminal } from '@/test/scenarioFixtures'

const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })
const s = scenarios[2]!
const D = 'Intermediate' as const

describe('buildTimeline', () => {
  it('lists snapshot changes newest first, with the creation last', () => {
    const t = buildTimeline(fixtureDetail(s))
    const kinds = t.map((e) => e.kind)
    expect(kinds.every((k) => k === 'snapshot' || k === 'event')).toBe(true)
    const first = t.at(-1)!
    expect(first.kind === 'snapshot' && first.changes[0]!.kind).toBe('created')
    const times = t.map((e) => Date.parse(e.at))
    expect([...times].sort((a, b) => b - a)).toEqual(times)
  })

  it('records rank, invalidation and target changes', () => {
    const all = buildTimeline(fixtureDetail(s)).flatMap((e) =>
      e.kind === 'snapshot' ? e.changes.map((c) => c.kind) : [],
    )
    expect(all).toContain('rank')
    expect(all).toContain('invalidation')
    expect(all).toContain('targets')
    expect(all).toContain('likelihood')
  })

  it('drops snapshots without changes and tiny likelihood moves', () => {
    const base = fixtureDetail(s, { snapshots: 1 })
    const same = { ...base.scenario, as_of: '2026-12-21T01:00:00Z' }
    const nudged = {
      ...base.scenario,
      as_of: '2026-12-21T02:00:00Z',
      relative_confidence: base.scenario.relative_confidence + 0.005,
    }
    const detail: ScenarioDetail = { ...base, history: [...base.history, same, nudged], events: [] }
    const t = buildTimeline(detail)
    expect(t).toHaveLength(1)
  })

  it('hides created and rescored events but keeps target_hit', () => {
    const t = buildTimeline(fixtureDetail(s))
    const events = t.filter((e) => e.kind === 'event')
    expect(events).toHaveLength(1)
    expect(events[0]!.kind === 'event' && events[0]!.event.type).toBe('target_hit')
  })

  it('puts an event before a snapshot at the same time', () => {
    const base = fixtureDetail(s, { snapshots: 2 })
    const at = base.history[1]!.as_of
    const detail: ScenarioDetail = {
      ...base,
      events: [{ ts: at, type: 'completed', payload: {} }],
    }
    expect(buildTimeline(detail)[0]!.kind).toBe('event')
  })
})

describe('a completed count', () => {
  it('keeps its rank change when it completes and moves up in one snapshot', () => {
    const base = fixtureDetail(s, { snapshots: 2 })
    const [a, b] = base.history
    const detail: ScenarioDetail = {
      ...base,
      history: [
        { ...a!, rank: 2, status: 'active' },
        { ...b!, rank: 1, status: 'completed', as_of: '2030-01-01T00:00:00Z' },
      ],
      events: [],
    }
    const t = buildTimeline(detail)
    const kinds = t.flatMap((e) => (e.kind === 'snapshot' ? e.changes.map((c) => c.kind) : []))
    expect(kinds).toContain('rank')
    expect(kinds).toContain('status')
  })
  it('drops the rank change only for invalidated and superseded counts', () => {
    const base = fixtureDetail(s, { snapshots: 2 })
    const [a, b] = base.history
    const ended = (status: 'invalidated' | 'superseded'): ScenarioDetail => ({
      ...base,
      history: [
        { ...a!, rank: 2, status: 'active' },
        { ...b!, rank: null, status },
      ],
      events: [],
    })
    for (const status of ['invalidated', 'superseded'] as const) {
      const kinds = buildTimeline(ended(status)).flatMap((e) =>
        e.kind === 'snapshot' ? e.changes.map((c) => c.kind) : [],
      )
      expect(kinds).not.toContain('rank')
    }
  })
})

describe('leaving the top 20', () => {
  it('adds an entry at left_as_of for a departed count, newest first', () => {
    const base = fixtureDetail({
      ...s,
      current: false,
      rank: null,
      left_as_of: '2030-01-01T00:00:00Z',
    })
    const t = buildTimeline(base)
    expect(t[0]).toEqual({ kind: 'left', at: '2030-01-01T00:00:00Z' })
  })
  it('adds nothing for a current count', () => {
    const t = buildTimeline(fixtureDetail({ ...s, left_as_of: '2030-01-01T00:00:00Z' }))
    expect(t.some((e) => e.kind === 'left')).toBe(false)
  })
})

describe('describeChange', () => {
  it('reads each change as a sentence', () => {
    expect(describeChange({ kind: 'created', rank: 4 }, D, 2, 'below')).toBe('Found at rank 4')
    expect(describeChange({ kind: 'rank', from: 4, to: 3 }, D, 2, 'below')).toBe(
      'Moved from rank 4 to rank 3',
    )
    expect(describeChange({ kind: 'rank', from: 5, to: null }, D, 2, 'below')).toContain(
      'out of the top 20',
    )
    expect(describeChange({ kind: 'likelihood', from: 0.2, to: 0.41 }, D, 2, 'below')).toBe(
      'Share of the ranking rose from 20% to 41%',
    )
    expect(describeChange({ kind: 'invalidation', from: 100, to: 120.5 }, D, 2, 'below')).toBe(
      'Invalid level moved from 100.00 to 120.50',
    )
    expect(describeChange({ kind: 'invalidation', from: 100, to: -26_820.57 }, D, 2, 'below')).toBe(
      'Invalid level moved from 100.00 to no level above zero',
    )
    expect(describeChange({ kind: 'position', to: 'wave 3 in progress' }, D, 2, 'below')).toBe(
      'Wave (3) in progress',
    )
    expect(describeChange({ kind: 'status', from: 'candidate', to: 'active' }, D, 2, 'below')).toBe(
      'Status changed from Candidate to Active',
    )
  })
})

describe('describeScenarioEvent', () => {
  it('reads the four terminal event types', () => {
    const d = (status: 'invalidated' | 'superseded' | 'completed' | 'target_hit') =>
      fixtureTerminal(s, status).events.at(-1)!
    expect(describeScenarioEvent(d('completed'), D, 2, 'below')).toBe('Completed')
    expect(describeScenarioEvent(d('target_hit'), D, 2, 'below')).toMatch(
      /^Target reached: .*–.*, Wave \(5\) as /,
    )
    expect(describeScenarioEvent(d('invalidated'), D, 2, 'below')).toMatch(
      /^Invalidated at [\d,.]+ \(trade through\)\. Wave \(5\) may not go below the end of wave \(4\)\.$/,
    )
    expect(describeScenarioEvent(d('superseded'), D, 2, 'below')).toMatch(
      /^Replaced at [\d,.]+\. Wave \(5\) may not/,
    )
  })
  it('reads a dropped count', () => {
    expect(
      describeScenarioEvent(
        { ts: 't', type: 'superseded', payload: { reason: 'dropped' } },
        D,
        2,
        'below',
      ),
    ).toBe('Replaced')
  })
  it('reads a wick supersession', () => {
    expect(
      describeScenarioEvent(
        { ts: 't', type: 'superseded', payload: { reason: 'wick' } },
        D,
        2,
        'below',
      ),
    ).toBe('Replaced (wick through the level)')
  })
  it('survives malformed payloads', () => {
    for (const type of ['target_hit', 'invalidated', 'superseded', 'completed'] as const) {
      expect(() =>
        describeScenarioEvent(
          { ts: 't', type, payload: { low: 'x', high: null, basis: 5, price: {}, rule: 3 } },
          D,
          2,
          'below',
        ),
      ).not.toThrow()
    }
    expect(
      describeScenarioEvent({ ts: 't', type: 'created', payload: {} }, D, 2, 'below'),
    ).toBeNull()
  })
})
