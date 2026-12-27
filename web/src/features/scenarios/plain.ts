/**
 * A count in plain words (spec: Words and hints): what the app reads, and where that is wrong.
 * Pure functions; the list, the details and the rows above the chart share them. The words say
 * what the app reads, never what price is going to do.
 */
import { CANDLE_LENGTHS, label } from '@/features/help/terms'
import { hasLevel, inProgressIndex } from '@/features/scenarios/format'
import { formatBasis } from '@/features/scenarios/notation'
import type { CalibratedLikelihood, Degree, Scenario } from '@/lib/contract'
import { formatClock, formatPct, formatPrice } from '@/lib/format'

export type Side = 'below' | 'above'

const MOTIVE: ReadonlySet<Scenario['pattern']> = new Set([
  'impulse',
  'leading_diagonal',
  'ending_diagonal',
])
const PARTS = [
  'first part',
  'link between the first and second part',
  'second part',
  'link between the second and third part',
  'third part',
]

/** The wave in progress: its place from 1 and its plain label; null for a finished pattern. */
export function waveNow(s: Scenario): { number: number; label: string } | null {
  const index = inProgressIndex(s)
  return index === -1 ? null : { number: index + 1, label: s.waves[index]!.label }
}

/** A finished impulse or diagonal whose correction the engine still follows (#104). */
export const correctionRunning = (s: Scenario) => s.position.includes('correction in progress')

/** The count has ended: the app does not read it this way any more. */
export const ended = (s: Scenario) => s.status === 'invalidated' || s.status === 'superseded'

/**
 * On which side of the invalid level the count is wrong (mirrors `hard_level`,
 * backend/src/swellchart/waves/position.py): against the count's direction, except for a finished
 * pattern and for waves C and E of a triangle.
 */
export function invalidSide(s: Scenario): Side {
  const now = waveNow(s)
  const flipped =
    now === null || (s.pattern === 'contracting_triangle' && (now.number === 3 || now.number === 5))
  return (s.direction === 'up') === flipped ? 'above' : 'below'
}

/**
 * Whether touching the level is already enough (`inclusive` in position.py): read from the rule it
 * sends, and for wave D of a triangle from where waves A and C ended.
 */
export function touchCounts(s: Scenario): boolean {
  const rule = s.invalidation.rule
  if (/^wave D beyond the end of wave B$/.test(rule)) {
    const a = s.waves[0]?.end.price
    const c = s.waves[2]?.end.price
    if (a == null || c == null) return false
    return s.direction === 'up' ? c >= a : c <= a
  }
  return /^wave \S+ (below|above) the start of wave 1$|^wave 4 (as long as|overlaps) |^wave X beyond |^wave B beyond the start of wave A$/.test(
    rule,
  )
}

/** "below", or "at or below" where touching the level is enough. */
export const pastSide = (s: Scenario) =>
  touchCounts(s) ? `at or ${invalidSide(s)}` : invalidSide(s)

/**
 * The engine's rule as people speak: "wave 5 below the end of wave 4" → "wave 5 may not go below
 * the end of wave 4". Waves keep their bare labels (WaveText writes them in the degree's own
 * notation). A rule it does not know stays as it is.
 */
export function ruleWords(rule: string, side: Side): string {
  const forms: [RegExp, (m: RegExpExecArray) => string][] = [
    [
      /^(wave \S+) (?:below|above) the start of wave 1$/,
      (m) => `${m[1]} may not reach the start of wave 1`,
    ],
    [/^(wave \S+) (?:below|above) (the end of .+)$/, (m) => `${m[1]} may not go ${side} ${m[2]}`],
    [/^wave 4 as long as wave 2$/, () => 'wave 4 may not grow as long as wave 2'],
    [/^wave 4 overlaps wave 1$/, () => 'wave 4 may not reach into wave 1'],
    [/^(wave X) beyond (the .+)$/, (m) => `${m[1]} may not reach ${m[2]}`],
    [/^wave B beyond the start of wave A$/, () => 'wave B may not reach the start of wave A'],
    [/^(wave \S+) beyond ([\d.]+% of wave .+)$/, (m) => `${m[1]} may not go further than ${m[2]}`],
    [/^(wave \S+) beyond its start$/, (m) => `${m[1]} may not go ${side} its start`],
    [
      /^(wave \S+) extends beyond its end$/,
      (m) => `${m[1]} has ended, so price may not go ${side} its end`,
    ],
    [/^(wave \S+) beyond (the end of .+)$/, (m) => `${m[1]} may not go ${side} ${m[2]}`],
  ]
  for (const [form, words] of forms) {
    const m = form.exec(rule)
    if (m) return `${words(m)}.`
  }
  return rule
}

/** Whether `price` stands past the invalid level. */
export function levelPassed(s: Scenario, price: number | null): boolean {
  const level = s.invalidation.price
  if (price === null || !hasLevel(level)) return false
  if (price === level) return touchCounts(s)
  return invalidSide(s) === 'below' ? price < level : price > level
}

/** The newest close the app has: its price, and when that candle closed (ms). */
export interface LastClose {
  price: number
  closedAt: number
}

/**
 * Whether `last` stands past the level and is not older than the count: an older close says
 * nothing about a count read after it.
 */
const passedSince = (s: Scenario, last: LastClose | null): boolean =>
  last !== null && last.closedAt >= Date.parse(s.as_of) && levelPassed(s, last.price)

/** Whether the wave in progress (or the correction of a finished pattern) goes up. */
function goingUp(s: Scenario): boolean {
  const now = waveNow(s)
  // Waves 1, 3, 5 and A, C, E go with the count, the others and a correction after it against it.
  const along = now !== null && now.number % 2 === 1
  return (s.direction === 'up') === along
}

/**
 * Whether a target area is behind price: the last close is past all of it, or the wave in progress
 * has touched its near edge since it began. The wave's own end is the farthest point the engine has
 * stored for it (it may lag the market, never lead it), and needs no newer close. A finished
 * pattern has no such point for what follows it, so only the last close tells.
 */
export function targetReached(
  s: Scenario,
  zone: readonly [number, number],
  last: LastClose | null,
): boolean {
  if (ended(s)) return false
  const up = goingUp(s)
  const now = waveNow(s)
  const extreme = now ? s.waves[now.number - 1]!.end.price : null
  if (extreme != null && (up ? extreme >= Math.min(...zone) : extreme <= Math.max(...zone)))
    return true
  if (last === null || last.closedAt < Date.parse(s.as_of)) return false
  return up ? last.price > Math.max(...zone) : last.price < Math.min(...zone)
}

/** A price area as text; one price where both ends read the same. */
export function areaText(
  zone: readonly [number, number],
  format: (n: number) => string,
  between = '–',
): string {
  const low = format(Math.min(...zone))
  const high = format(Math.max(...zone))
  return low === high ? low : `${low}${between}${high}`
}

/** What to say under a count when price has been at every one of its targets, or null. */
export function allReachedNote(
  s: Scenario,
  decimals: number,
  last: LastClose | null,
): string | null {
  if (s.targets.length === 0 || !s.targets.every((t) => targetReached(s, t.zone, last))) return null
  const reached = 'The price has reached all targets of this count.'
  const says = 'it no longer says how far the move goes.'
  const level = s.invalidation.price
  if (!hasLevel(level) || passedSince(s, last))
    return `${reached} It no longer says how far the move goes.`
  const until = s.invalidation.trigger === 'close_beyond' ? 'a candle closes' : 'the price goes'
  return `${reached} It stays valid until ${until} ${invalidSide(s)} ${formatPrice(level, decimals)}, but ${says}`
}

/** "Going up, wave 3 of 5" (the table of the plan, "Count sentence"). */
export function countPhrase(s: Scenario): string {
  const now = waveNow(s)
  const motive = MOTIVE.has(s.pattern)
  if (!now) {
    if (!motive) return 'Correction finished'
    const running = correctionRunning(s) ? ', its correction still running' : ''
    return `Move ${s.direction} finished${running}`
  }
  if (motive) {
    const pause = now.number % 2 === 0 ? 'pause in ' : ''
    return `Going ${s.direction}, ${pause}wave ${now.label} of 5`
  }
  if (s.pattern === 'contracting_triangle') return `Sideways triangle, wave ${now.label} of A to E`
  if (s.pattern === 'combination') return `Sideways correction, ${PARTS[now.number - 1]}`
  return `Correction ${s.direction}, wave ${now.label} of A, B, C`
}

/** The short form for phones: "Up, wave 3 of 5". */
export function shortPhrase(s: Scenario): string {
  const now = waveNow(s)
  if (!now) return MOTIVE.has(s.pattern) ? 'Move finished' : 'Correction finished'
  if (MOTIVE.has(s.pattern)) {
    const way = s.direction === 'up' ? 'Up' : 'Down'
    return now.number % 2 === 0
      ? `${way}, pause in wave ${now.label}`
      : `${way}, wave ${now.label} of 5`
  }
  if (s.pattern === 'contracting_triangle') return `Triangle, wave ${now.label}`
  if (s.pattern === 'combination') return 'Sideways correction'
  return `Correction, wave ${now.label}`
}

/** The phrase as it stands after "reads this as". */
function inSentence(s: Scenario): string {
  if (!waveNow(s)) {
    if (!MOTIVE.has(s.pattern)) return 'a finished correction'
    const running = correctionRunning(s) ? ' whose correction is still running' : ''
    return `a finished move ${s.direction}${running}`
  }
  const phrase = countPhrase(s)
  const lower = phrase.charAt(0).toLowerCase() + phrase.slice(1)
  return MOTIVE.has(s.pattern) ? lower : `a ${lower}`
}

/**
 * One sentence: what the app reads, and where that is wrong. `last` is the newest close the
 * caller has; with it the sentence says when the level is already passed.
 */
export function countSentence(
  s: Scenario,
  decimals: number,
  last: LastClose | null = null,
): string {
  const read = inSentence(s)
  const level = hasLevel(s.invalidation.price) ? formatPrice(s.invalidation.price, decimals) : null
  const side = pastSide(s)
  if (ended(s)) return `The app no longer reads this as ${read}.`
  if (level === null) return `The app reads this as ${read}; it has no invalid level above zero.`
  if (passedSince(s, last))
    return `The app reads this as ${read}, but the last close is already ${last!.price === s.invalidation.price ? 'at' : invalidSide(s)} ${level}; the app checks the count again at its next analysis.`
  return s.invalidation.trigger === 'close_beyond'
    ? `The app reads this as ${read}; it is wrong if a candle closes ${side} ${level}.`
    : `The app reads this as ${read}; it is wrong if price trades ${side} ${level}.`
}

/** The warning under a level that the last close has passed, or null. */
export function passedWarning(s: Scenario, last: LastClose | null): string | null {
  if (ended(s) || !passedSince(s, last)) return null
  const where = last!.price === s.invalidation.price ? 'at' : invalidSide(s)
  return `The last close is ${where} this level. The app checks the count again at its next analysis.`
}

export interface Line {
  /** Before the part in bold. */
  lead: string
  strong: string
  /** After it. */
  rest: string
}

/** The first line of the details: the pattern, then where price is in it. */
export function detailsLine(s: Scenario): Line {
  const now = waveNow(s)
  const motive = MOTIVE.has(s.pattern)
  const triangle = s.pattern === 'contracting_triangle'
  const pattern = motive
    ? `A move ${s.direction} in five waves.`
    : triangle
      ? 'A sideways pause in five swings.'
      : s.pattern === 'combination'
        ? 'Two or three corrections in a row.'
        : 'A correction in three waves.'
  if (!now && ended(s))
    return { lead: `${pattern} The app read it as `, strong: 'finished', rest: '.' }
  if (!now)
    return {
      lead: `${pattern} It is `,
      strong: 'finished',
      rest: correctionRunning(s) ? '. The correction after it is still running.' : '.',
    }
  const was = ended(s)
  const strong = motive
    ? `wave ${now.label} of 5`
    : triangle
      ? `swing ${now.label}`
      : s.pattern === 'combination'
        ? `the ${PARTS[now.number - 1]}`
        : `wave ${now.label}`
  const against = motive && now.number % 2 === 0
  return {
    lead: `${pattern} Price ${was ? 'was' : 'is'} in `,
    strong,
    rest: against ? `. This wave ${was ? 'went' : 'goes'} against the move.` : '.',
  }
}

const ORDINALS = ['first', 'second', 'third']

/** "first of 8 counts". */
export function placeText(rank: number, total: number): string {
  const tail = rank % 100 > 10 && rank % 100 < 14 ? 'th' : ['th', 'st', 'nd', 'rd'][rank % 10]
  const place = ORDINALS[rank - 1] ?? `${rank}${tail ?? 'th'}`
  return `${place} of ${total} ${total === 1 ? 'count' : 'counts'}`
}

/** "3.3% below the last close", with the rounding of `decimals`. */
export function awayText(pct: number, decimals: number): string {
  const size = formatPct(pct, decimals).replace(/^[+−]/, '')
  if (Number(size.slice(0, -1)) === 0) return `${size} from the last close`
  return `${size} ${pct > 0 ? 'above' : 'below'} the last close`
}

/** The same for the two edges of a price area, `low` first. */
export function awayRangeText(low: number, high: number, decimals: number): string {
  const a = awayText(low, decimals)
  const b = awayText(high, decimals)
  if (a === b) return a
  const way = (t: string) => t.split(' ')[1]!
  const size = (t: string) => t.split(' ')[0]!
  // "from": an edge that rounds to the last close itself takes the side of the other edge.
  const side = way(a) === 'from' ? way(b) : way(a)
  const other = way(b) === 'from' ? side : way(b)
  return side === other && side !== 'from'
    ? `${size(a)} to ${size(b)} ${side} the last close`
    : side === 'from'
      ? a
      : `${a.replace(' the last close', '')} to ${b}`
}

/**
 * Why a target stands where it does, in words: "3 = 1.618 × 1" → "Wave 3 as 1.618 times wave 1".
 * With a degree the waves are written in its notation. A form it does not know stays as it is.
 */
export function basisWords(basis: string, degree: Degree | null): string {
  // Another candle length's target: prefixed, and already written in that count's notation.
  const other = /^(15m|1h|4h|1d|1w): (.+)$/.exec(basis)
  if (other) {
    const words = basisWords(other[2]!, null)
    const tf = CANDLE_LENGTHS[other[1] as keyof typeof CANDLE_LENGTHS]
    return `On ${tf} candles: ${words.charAt(0).toLowerCase()}${words.slice(1)}`
  }
  const text = degree ? formatBasis(basis, degree) : basis.replace(/\(0→(\d)\)/, '1–$1')
  const name = (ref: string) => {
    const span = /^(\S+)–(\S+)$/.exec(ref)
    if (span) return `waves ${span[1]} to ${span[2]}`
    const widest = /^widest of (\S+)$/.exec(ref)
    return widest ? `the widest part of wave ${widest[1]}` : `wave ${ref}`
  }
  const at = /^(\S+) at the (end|start) of (.+)$/.exec(text)
  if (at) {
    const what = at[1] === 'Correction' ? 'The correction' : `Wave ${at[1]}`
    return `${what} to the ${at[2]} of wave ${at[3]}`
  }
  const times = /^(.+?) = (.+?) × (.+)$/.exec(text)
  if (!times) return text
  const [, label, ratio, ref] = times as unknown as [string, string, string, string]
  const what = label === 'Correction' ? 'The correction' : `Wave ${label}`
  return `${what} as ${ratio} times ${name(ref)}`
}

/** What a measured figure was counted on. */
export const calibratedName = (f: CalibratedLikelihood) =>
  f.basis === 'counts' ? label('calibrated') : 'Measured on past plans'

/** "last changed today 03:00", or with the day. A count is checked at every candle close. */
export function changedText(asOf: string, now = new Date()): string {
  const clock = formatClock(asOf, now)
  return `last changed ${/^\d\d:\d\d$/.test(clock) ? 'today ' : ''}${clock}`
}
