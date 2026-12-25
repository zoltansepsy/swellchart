import { describe, expect, it } from 'vitest'

import {
  defaultCancel,
  directionOf,
  draftOf,
  draftProblems,
  emptyDraft,
  emptyStage,
  reversalOf,
  stagesOf,
  typedZone,
  type FormDraft,
  type StageDraft,
} from '@/features/roadmap/draft'
import { roadMaps } from '@/test/roadMapFixtures'

const stored = () => draftOf(roadMaps.waiting)

/** The stored map's form with one field of one stage changed. */
function change(i: number, over: Partial<StageDraft>): [FormDraft, string] {
  const draft = stored()
  draft.stages[i] = { ...draft.stages[i]!, ...over }
  return [draft, `${draft.stages[i]!.key}.${Object.keys(over)[0]}`]
}

describe('the road map form', () => {
  it('reads a stored map back as it was', () => {
    const draft = stored()
    expect(draftProblems(draft)).toEqual({})
    expect(draft.reversal).toBe('10')
    expect(reversalOf(draft)).toBe(0.1)
    expect(stagesOf(draft).map((s) => [s.direction, s.low, s.high, s.was])).toEqual([
      ['down', 31_000, 33_000, 1],
      ['up', 90_000, 100_000, 2],
      ['down', 2_700, 3_300, 3],
      ['up', 126_199.63, null, 4],
    ])
  })

  it('sends the stored reversal until the field is changed', () => {
    const draft = draftOf({ ...roadMaps.waiting, reversal: 0.1234 })
    expect(draft.reversal).toBe('12.3')
    expect(reversalOf(draft)).toBe(0.1234)
    expect(reversalOf({ ...draft, reversal: '15' })).toBe(0.15)
  })

  it('alternates directions from the first', () => {
    const draft = { ...emptyDraft('BTCUSDT@binance-spot', 0.1), first: 'up' as const }
    draft.stages = [emptyStage(), emptyStage(), emptyStage()]
    expect([0, 1, 2].map((i) => directionOf(draft, i))).toEqual(['up', 'down', 'up'])
  })

  it('asks for a name and the price a new stage needs', () => {
    const draft = emptyDraft('BTCUSDT@binance-spot', 0.1)
    expect(Object.keys(draftProblems(draft))).toEqual(['name', `${draft.stages[0]!.key}.high`])
  })

  it.each([
    [1, { low: '30000' }, "Must not start below stage 1's zone"],
    [2, { high: '95000' }, "Must not reach above stage 2's zone"],
    [0, { low: '34000' }, null],
    [0, { cancelBelow: '32000' }, 'Must be under the zone'],
    [0, { cancelAbove: '32000' }, 'Must be over the zone'],
    [0, { to: '2026-12-31' }, 'Is before the earliest date'],
    [1, { from: '2026-12-01' }, 'Is before stage 1 starts'],
  ])('checks stage %i: %o', (i, over, message) => {
    const [draft, field] = change(i, over)
    const problems = draftProblems(draft)
    if (message === null) expect(Object.values(problems)).toContain('Must be above the lower price')
    else expect(problems[field]).toBe(message)
  })

  it('says which level cancels a stage when none is typed', () => {
    expect(defaultCancel(stored(), 0)).toBeNull()
    expect(defaultCancel(stored(), 1)).toBe("31,000 (stage 1's low)")
    expect(defaultCancel(stored(), 2)).toBe("100,000 (stage 2's high)")
  })
})

describe('typedZone', () => {
  const zone = (low: string, high: string) => typedZone({ ...emptyStage(), low, high })

  it('reads a zone, with an end left open', () => {
    expect(zone('31,000', '33000')).toEqual({ low: 31_000, high: 33_000 })
    expect(zone('126199.63', '')).toEqual({ low: 126_199.63, high: null })
  })

  it('has none for nothing typed, a bad price or a zone upside down', () => {
    for (const [low, high] of [
      ['', ''],
      ['abc', '5'],
      ['0', ''],
      ['5', '5'],
    ] as const) {
      expect(zone(low, high)).toBeNull()
    }
  })
})
