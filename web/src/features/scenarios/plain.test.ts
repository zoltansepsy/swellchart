import { describe, expect, it } from 'vitest'

import {
  awayRangeText,
  awayText,
  basisWords,
  countPhrase,
  countSentence,
  detailsLine,
  invalidSide,
  levelPassed,
  passedWarning,
  placeText,
  ruleWords,
  touchCounts,
  shortPhrase,
  targetReached,
  allReachedNote,
  areaText,
  changedText,
} from '@/features/scenarios/plain'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import type { Direction, Pattern, Scenario, Wave } from '@/lib/contract'

/** A count of `pattern` in wave `n` (n past the last label: finished). */
function count(
  pattern: Pattern,
  direction: Direction,
  labels: string[],
  running: boolean,
  over: Partial<Scenario> = {},
): Scenario {
  const waves: Wave[] = labels.map((label, i) => ({
    label,
    start: {},
    end: {},
    confirmed: !running || i < labels.length - 1,
  }))
  return {
    scenario_id: 'x',
    instrument: 'BTCUSDT@binance-spot',
    timeframe: '1d',
    degree: 'Intermediate',
    pattern,
    direction,
    position: running ? `wave ${labels.at(-1)} in progress` : 'complete',
    waves,
    invalidation: { price: 100, rule: 'a rule', trigger: 'trade_through' },
    targets: [],
    score: 0.5,
    relative_confidence: 0.4,
    score_breakdown: {},
    parent_id: null,
    children: [],
    as_of: '2026-01-01T00:00:00Z',
    status: 'active',
    ...over,
  }
}

/** A close that came after the count was read. */
const closed = (price: number) => ({ price, closedAt: Date.parse('2026-01-02T00:00:00Z') })

const FIVE = ['1', '2', '3', '4', '5']
const ABC = ['A', 'B', 'C']
const ABCDE = ['A', 'B', 'C', 'D', 'E']
const WXYXZ = ['W', 'X', 'Y', 'X', 'Z']

/** Every pattern and wave, as `[pattern, labels, up phrase, up short, side of an upward count]`. */
const EVERY: [Pattern, string[], string, string, 'below' | 'above'][] = [
  ...(['impulse', 'leading_diagonal', 'ending_diagonal'] as const).flatMap((pattern) =>
    FIVE.map((label, i): [Pattern, string[], string, string, 'below'] => {
      const pause = i % 2 === 1
      return [
        pattern,
        FIVE.slice(0, i + 1),
        `Going up, ${pause ? 'pause in ' : ''}wave ${label} of 5`,
        pause ? `Up, pause in wave ${label}` : `Up, wave ${label} of 5`,
        'below',
      ]
    }),
  ),
  ...(['zigzag', 'flat'] as const).flatMap((pattern) =>
    ABC.map((label, i): [Pattern, string[], string, string, 'below'] => [
      pattern,
      ABC.slice(0, i + 1),
      `Correction up, wave ${label} of A, B, C`,
      `Correction, wave ${label}`,
      'below',
    ]),
  ),
  ...ABCDE.map((label, i): [Pattern, string[], string, string, 'below' | 'above'] => [
    'contracting_triangle',
    ABCDE.slice(0, i + 1),
    `Sideways triangle, wave ${label} of A to E`,
    `Triangle, wave ${label}`,
    label === 'C' || label === 'E' ? 'above' : 'below',
  ]),
  ...[
    'first part',
    'link between the first and second part',
    'second part',
    'link between the second and third part',
    'third part',
  ].map((part, i): [Pattern, string[], string, string, 'below'] => [
    'combination',
    WXYXZ.slice(0, i + 1),
    `Sideways correction, ${part}`,
    'Sideways correction',
    'below',
  ]),
]

describe.each(['up', 'down'] as const)('every pattern and wave, %s', (direction) => {
  const mirror = (text: string) =>
    direction === 'up' ? text : text.replace(/\bUp\b/, 'Down').replace(/\bup\b/, 'down')

  it.each(EVERY)('%s %j', (pattern, labels, phrase, short, upSide) => {
    const s = count(pattern, direction, labels, true)
    const side = direction === 'up' ? upSide : upSide === 'below' ? 'above' : 'below'
    expect(countPhrase(s)).toBe(mirror(phrase))
    expect(shortPhrase(s)).toBe(mirror(short))
    expect(invalidSide(s)).toBe(side)
    const sentence = countSentence(s, 2)
    expect(sentence).toMatch(/^The app reads this as (going|a )/)
    expect(sentence).toContain(`it is wrong if price trades ${side} 100.00.`)
    expect(sentence).not.toMatch(/\b(will|signal|probab)/i)
    const line = detailsLine(s)
    expect(`${line.lead}${line.strong}${line.rest}`).toMatch(/\. Price is in [^.]+\./)
  })

  it.each([
    [
      'impulse',
      FIVE,
      `Move ${direction} finished`,
      'Move finished',
      `a finished move ${direction}`,
    ],
    ['zigzag', ABC, 'Correction finished', 'Correction finished', 'a finished correction'],
    ['flat', ABC, 'Correction finished', 'Correction finished', 'a finished correction'],
    [
      'contracting_triangle',
      ABCDE,
      'Correction finished',
      'Correction finished',
      'a finished correction',
    ],
    ['combination', ABC, 'Correction finished', 'Correction finished', 'a finished correction'],
  ] as const)('a finished %s', (pattern, labels, phrase, short, read) => {
    const s = count(pattern, direction, [...labels], false)
    const side = direction === 'up' ? 'above' : 'below'
    expect(countPhrase(s)).toBe(phrase)
    expect(shortPhrase(s)).toBe(short)
    expect(invalidSide(s)).toBe(side)
    expect(countSentence(s, 2)).toBe(
      `The app reads this as ${read}; it is wrong if price trades ${side} 100.00.`,
    )
    const line = detailsLine(s)
    expect(line.strong).toBe('finished')
  })

  it('says a passed level is passed', () => {
    const s = count('impulse', direction, ['1', '2', '3'], true)
    const side = direction === 'up' ? 'below' : 'above'
    const past = closed(direction === 'up' ? 99 : 101)
    expect(levelPassed(s, past.price)).toBe(true)
    expect(levelPassed(s, 100)).toBe(false)
    expect(levelPassed(s, null)).toBe(false)
    for (const trigger of ['trade_through', 'close_beyond'] as const) {
      const c = { ...s, invalidation: { ...s.invalidation, trigger } }
      expect(countSentence(c, 2, past)).toBe(
        `The app reads this as going ${direction}, wave 3 of 5, but the last close is already ${side} 100.00; the app checks the count again at its next analysis.`,
      )
      expect(passedWarning(c, past)).toBe(
        `The last close is ${side} this level. The app checks the count again at its next analysis.`,
      )
    }
    expect(passedWarning(s, closed(100))).toBeNull()
    const byClose = { ...s, invalidation: { ...s.invalidation, trigger: 'close_beyond' as const } }
    expect(countSentence(byClose, 2)).toContain(`wrong if a candle closes ${side} 100.00.`)
  })

  it('does not warn from a close older than the count', () => {
    const s = count('impulse', direction, ['1', '2', '3'], true)
    const price = direction === 'up' ? 99 : 101
    const old = { price, closedAt: Date.parse(s.as_of) - 1 }
    expect(passedWarning(s, old)).toBeNull()
    expect(countSentence(s, 2, old)).toContain('it is wrong if price trades')
    expect(passedWarning(s, { price, closedAt: Date.parse(s.as_of) })).not.toBeNull()
  })
})

describe('the sentence', () => {
  const s = count('impulse', 'up', ['1', '2', '3'], true)

  it('is the same without targets', () => {
    expect(s.targets).toEqual([])
    expect(countSentence(s, 1)).toBe(
      'The app reads this as going up, wave 3 of 5; it is wrong if price trades below 100.0.',
    )
  })

  it('says when there is no level', () => {
    const none = { ...s, invalidation: { ...s.invalidation, price: -5 } }
    expect(countSentence(none, 2, closed(1))).toBe(
      'The app reads this as going up, wave 3 of 5; it has no invalid level above zero.',
    )
    expect(levelPassed(none, 1)).toBe(false)
  })

  it('does not say the app reads an ended count', () => {
    for (const status of ['invalidated', 'superseded'] as const) {
      const over = { ...s, status }
      expect(countSentence(over, 2, closed(1))).toBe(
        'The app no longer reads this as going up, wave 3 of 5.',
      )
      expect(passedWarning(over, closed(1))).toBeNull()
      expect(detailsLine(over).lead).toContain('Price was in')
    }
  })

  it('tells a finished superseded count in the past', () => {
    const done = count('impulse', 'up', FIVE, false, {
      status: 'superseded',
      position: 'impulse complete, correction in progress',
    })
    expect(detailsLine(done)).toEqual({
      lead: 'A move up in five waves. The app read it as ',
      strong: 'finished',
      rest: '.',
    })
  })

  it.each([
    // the wave in progress, its pattern direction, whether price is going up
    [['1'], 'up', true],
    [['1', '2'], 'up', false],
    [['1', '2', '3', '4', '5'], 'up', true],
    [['1', '2', '3', '4', '5'], 'down', false],
  ] as const)('knows a target is passed in waves %s of a count %s', (labels, way, up) => {
    const c = count('impulse', way, [...labels], true)
    const above = closed(120)
    const below = closed(80)
    expect(targetReached(c, [90, 110], up ? above : below)).toBe(true)
    expect(targetReached(c, [90, 110], up ? below : above)).toBe(false)
    expect(targetReached(c, [90, 110], closed(100))).toBe(false)
  })

  it('judges a target of a finished move by its correction, against the move', () => {
    const done = count('impulse', 'up', FIVE, false)
    expect(targetReached(done, [90, 110], closed(80))).toBe(true)
    expect(targetReached(done, [90, 110], closed(120))).toBe(false)
    expect(targetReached({ ...done, status: 'superseded' }, [90, 110], closed(80))).toBe(false)
    expect(targetReached(done, [90, 110], { price: 80, closedAt: 0 })).toBe(false)
  })

  it('says a correction is still running after a finished move', () => {
    const done = count('impulse', 'down', FIVE, false, {
      position: 'impulse complete, correction in progress',
    })
    expect(countPhrase(done)).toBe('Move down finished, its correction still running')
    expect(countSentence(done, 0)).toContain(
      'a finished move down whose correction is still running;',
    )
    expect(detailsLine(done).rest).toBe('. The correction after it is still running.')
  })

  it('says a pause goes against the move', () => {
    expect(detailsLine(count('impulse', 'down', ['1', '2'], true))).toEqual({
      lead: 'A move down in five waves. Price is in ',
      strong: 'wave 2 of 5',
      rest: '. This wave goes against the move.',
    })
  })
})

describe('words for figures', () => {
  it('names the place in the ranking', () => {
    expect(placeText(1, 8)).toBe('first of 8 counts')
    expect(placeText(4, 20)).toBe('4th of 20 counts')
    expect(placeText(11, 20)).toBe('11th of 20 counts')
  })

  it('says which side of the last close', () => {
    expect(awayText(-3.34, 1)).toBe('3.3% below the last close')
    expect(awayText(26, 2)).toBe('26.00% above the last close')
    expect(awayText(0.001, 1)).toBe('0.0% from the last close')
    expect(awayRangeText(-1.59, -1.05, 2)).toBe('1.59% to 1.05% below the last close')
    expect(awayRangeText(-0.5, 0.3, 1)).toBe('0.5% below to 0.3% above the last close')
    expect(awayRangeText(0, 1.2, 2)).toBe('0.00% to 1.20% above the last close')
    expect(awayRangeText(-1.2, 0, 2)).toBe('1.20% to 0.00% below the last close')
    expect(awayRangeText(0, 0.001, 2)).toBe('0.00% from the last close')
  })

  it.each([
    ['3 = 1.618 × 1', 'Wave (3) as 1.618 times wave (1)'],
    ['5 = 0.382 × (0→3)', 'Wave (5) as 0.382 times waves (1) to (3)'],
    ['2 = 0.5–0.786 × 1', 'Wave (2) as 0.5–0.786 times wave (1)'],
    ['E = 1 × widest of D', 'Wave (E) as 1 times the widest part of wave (D)'],
    ['Correction = 0.382 × (0→5)', 'The correction as 0.382 times waves (1) to (5)'],
    ['Correction at the end of 4', 'The correction to the end of wave (4)'],
    ['something else', 'something else'],
  ])('puts %s in words', (basis, words) => {
    expect(basisWords(basis, 'Intermediate')).toBe(words)
  })

  // The forms of targets.py `foreign_members`: the timeframe, then `notation.basis`.
  it.each([
    ['1d: ③ = 1.618 × ①', 'On 1 day candles: wave ③ as 1.618 times wave ①'],
    [
      '1w: Correction = 0.382 × (1)–(5)',
      'On 1 week candles: the correction as 0.382 times waves (1) to (5)',
    ],
    ['4h: 5 = 1 × 1', 'On 4 hour candles: wave 5 as 1 times wave 1'],
    [
      '1h: Correction at the end of (4)',
      'On 1 hour candles: the correction to the end of wave (4)',
    ],
    [
      '15m: (4) at the start of 4 of (3)',
      'On 15 minute candles: wave (4) to the start of wave 4 of (3)',
    ],
    [
      '1d: C of (4) = 1.272 × A of (4)',
      'On 1 day candles: wave C of (4) as 1.272 times wave A of (4)',
    ],
    ['1w: ⑤ = 1 × widest of ④', 'On 1 week candles: wave ⑤ as 1 times the widest part of wave ④'],
  ])('puts %s of another candle length in words, in its own notation', (basis, words) => {
    expect(basisWords(basis, 'Minor')).toBe(words)
  })

  it('writes plain labels for screen readers', () => {
    expect(basisWords('5 = 0.382 × (0→3)', null)).toBe('Wave 5 as 0.382 times waves 1 to 3')
  })
})

// The rules of position.py `hard_level`, with whether touching the level crosses it.
describe('the rule as people speak', () => {
  it.each([
    ['wave 1 beyond its start', 'wave 1 may not go below its start.', false],
    ['wave 2 below the start of wave 1', 'wave 2 may not reach the start of wave 1.', true],
    ['wave 3 below the end of wave 2', 'wave 3 may not go below the end of wave 2.', false],
    ['wave 5 below the end of wave 4', 'wave 5 may not go below the end of wave 4.', false],
    ['wave 4 overlaps wave 1', 'wave 4 may not reach into wave 1.', true],
    ['wave 4 as long as wave 2', 'wave 4 may not grow as long as wave 2.', true],
    ['wave B beyond the start of wave A', 'wave B may not reach the start of wave A.', true],
    ['wave B beyond 138.2% of wave A', 'wave B may not go further than 138.2% of wave A.', false],
    ['wave C beyond the end of wave B', 'wave C may not go below the end of wave B.', false],
    ['wave E beyond the end of wave C', 'wave E may not go below the end of wave C.', false],
    ['wave X beyond the start of wave W', 'wave X may not reach the start of wave W.', true],
    ['wave X beyond the end of the first X', 'wave X may not reach the end of the first X.', true],
    [
      'wave Z beyond the end of the second X',
      'wave Z may not go below the end of the second X.',
      false,
    ],
    [
      'wave 5 extends beyond its end',
      'wave 5 has ended, so price may not go below its end.',
      false,
    ],
    ['a rule of tomorrow', 'a rule of tomorrow', false],
  ])('%s', (rule, words, touch) => {
    const s = count('impulse', 'up', ['1', '2'], true)
    expect(ruleWords(rule, 'below')).toBe(words)
    expect(touchCounts({ ...s, invalidation: { ...s.invalidation, rule } })).toBe(touch)
  })

  it('reads wave D of a triangle from where waves A and C ended', () => {
    const d = count('contracting_triangle', 'up', ['A', 'B', 'C', 'D'], true)
    d.invalidation = { ...d.invalidation, rule: 'wave D beyond the end of wave B' }
    d.waves[0]!.end = { price: 120 }
    d.waves[2]!.end = { price: 110 }
    expect(touchCounts(d)).toBe(false)
    d.waves[2]!.end = { price: 120 }
    expect(touchCounts(d)).toBe(true)
  })

  it('counts a touch where the engine does', () => {
    const s = count('impulse', 'up', ['1', '2'], true)
    s.invalidation = { ...s.invalidation, rule: 'wave 2 below the start of wave 1' }
    expect(levelPassed(s, 100)).toBe(true)
    expect(passedWarning(s, closed(100))).toMatch(/^The last close is at this level\./)
    expect(countSentence(s, 2)).toContain('if price trades at or below 100.00.')
  })
})

describe('targets already reached', () => {
  /** A count whose wave in progress has run as far as `extreme`. */
  const at = (
    pattern: Pattern,
    direction: Direction,
    labels: string[],
    extreme: number,
    level: number,
    zones: [number, number][],
  ) => {
    const c = count(pattern, direction, labels, true, {
      invalidation: { price: level, rule: 'a rule', trigger: 'trade_through' },
      targets: zones.map((zone) => ({ zone, basis: [], strength: 0.5, confluence: [] })),
    })
    c.waves[labels.length - 1]!.end = { price: extreme }
    return c
  }
  // Wave C of a zigzag down: it ran to 40,832.87, past both targets, and came part of the way back.
  const owner = at('zigzag', 'down', ABC, 40_832.87, 87_395.67, [
    [54_294.56, 54_294.56],
    [49_174.51, 49_174.51],
  ])
  const last = closed(49_865)

  it('knows a target the wave has touched, though price has come back', () => {
    for (const t of owner.targets) expect(targetReached(owner, t.zone, last)).toBe(true)
    // The stored extreme needs no close.
    expect(targetReached(owner, owner.targets[1]!.zone, null)).toBe(true)
  })

  it('says that all are reached and what still proves the count wrong', () => {
    expect(allReachedNote(owner, 2, last)).toBe(
      'The price has reached all targets of this count. It stays valid until the price goes above 87,395.67, but it no longer says how far the move goes.',
    )
  })

  it('leaves the level out where there is none', () => {
    const none = { ...owner, invalidation: { ...owner.invalidation, price: 0 } }
    expect(allReachedNote(none, 2, last)).toBe(
      'The price has reached all targets of this count. It no longer says how far the move goes.',
    )
  })

  it('judges a count up, and a fourth wave against its count', () => {
    const up = at('impulse', 'up', ['1', '2', '3'], 130, 90, [[120, 125]])
    expect(targetReached(up, up.targets[0]!.zone, closed(110))).toBe(true)
    expect(allReachedNote(up, 0, closed(110))).toContain('until the price goes below 90,')
    const fourth = at('impulse', 'up', ['1', '2', '3', '4'], 104, 90, [[100, 105]])
    expect(targetReached(fourth, fourth.targets[0]!.zone, closed(115))).toBe(true)
    expect(targetReached(fourth, [90, 95], closed(115))).toBe(false)
  })

  it('keeps quiet about a target that is not reached', () => {
    const up = at('impulse', 'up', ['1', '2', '3'], 119, 90, [
      [100, 110],
      [120, 125],
    ])
    expect(targetReached(up, [120, 125], closed(110))).toBe(false)
    expect(allReachedNote(up, 0, closed(110))).toBeNull()
  })

  it('writes one price where both ends read the same', () => {
    const p = (n: number) => n.toFixed(2)
    expect(areaText([54_294.561, 54_294.559], p)).toBe('54294.56')
    expect(areaText([110, 100], p)).toBe('100.00–110.00')
    expect(awayRangeText(-1.401, -1.399, 1)).toBe('1.4% below the last close')
  })

  it('says when a count last changed, with the day when it was not today', () => {
    const now = new Date(2026, 11, 27, 23, 0)
    expect(changedText(new Date(2026, 11, 27, 3, 0).toISOString(), now)).toBe(
      'last changed today 03:00',
    )
    expect(changedText(new Date(2026, 11, 26, 3, 0).toISOString(), now)).toBe(
      'last changed 26 Dec 03:00',
    )
  })
})
