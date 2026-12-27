/**
 * A count in plain words (spec: Words and hints): what the app reads, and where that is wrong.
 * Pure functions; the list, the details and the rows above the chart share them. The words say
 * what the app reads, never what price is going to do.
 */
import { CANDLE_LENGTHS, label } from '@/features/help/terms'
import { hasLevel, inProgressIndex } from '@/features/scenarios/format'
import { formatBasis } from '@/features/scenarios/notation'
import type { CalibratedLikelihood, Degree, Scenario } from '@/lib/contract'
import { formatPct, formatPrice } from '@/lib/format'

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

/** Whether `price` stands past the invalid level. */
export function levelPassed(s: Scenario, price: number | null): boolean {
  const level = s.invalidation.price
  if (price === null || !hasLevel(level)) return false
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

/** Whether the last close is beyond the whole target area, in the direction price is going. */
export function targetPassed(
  s: Scenario,
  zone: readonly [number, number],
  last: LastClose | null,
): boolean {
  if (ended(s) || last === null || last.closedAt < Date.parse(s.as_of)) return false
  return goingUp(s) ? last.price > Math.max(...zone) : last.price < Math.min(...zone)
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
  const side = invalidSide(s)
  if (ended(s)) return `The app no longer reads this as ${read}.`
  if (level === null) return `The app reads this as ${read}; it has no invalid level above zero.`
  if (passedSince(s, last))
    return `The app reads this as ${read}, but the last close is already ${side} ${level}; the app checks the count again at its next analysis.`
  return s.invalidation.trigger === 'close_beyond'
    ? `The app reads this as ${read}; it is wrong if a candle closes ${side} ${level}.`
    : `The app reads this as ${read}; it is wrong if price trades ${side} ${level}.`
}

/** The warning under a level that the last close has passed, or null. */
export function passedWarning(s: Scenario, last: LastClose | null): string | null {
  if (ended(s) || !passedSince(s, last)) return null
  return `The last close is ${invalidSide(s)} this level. The app checks the count again at its next analysis.`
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
