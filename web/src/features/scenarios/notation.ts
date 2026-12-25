import type { Degree } from '@/lib/contract'

/**
 * Degree notation (spec: Elliott Wave engine › Degrees). The engine labels waves 1–5, A–E and W–Z;
 * the UI draws them in the degree's own notation. Only bare labels are converted, so labels the
 * backend already decorates (#22) pass through unchanged and the functions are idempotent.
 */
const BARE = /^(?:[1-5]|[A-EW-Z])$/

const DEGREES: readonly Degree[] = [
  'Cycle',
  'Primary',
  'Intermediate',
  'Minor',
  'Minute',
  'Minuette',
]
const ROMAN = ['I', 'II', 'III', 'IV', 'V']
const CIRCLED_NUMBER = ['①', '②', '③', '④', '⑤']
const CIRCLED_UPPER: Record<string, string> = {
  A: 'Ⓐ',
  B: 'Ⓑ',
  C: 'Ⓒ',
  D: 'Ⓓ',
  E: 'Ⓔ',
  W: 'Ⓦ',
  X: 'Ⓧ',
  Y: 'Ⓨ',
  Z: 'Ⓩ',
}

function index(label: string): number {
  return Number(label) - 1
}

/** The next degree down; below Minuette labels are written plain, like Minute. */
function lowerDegree(degree: Degree): Degree {
  return DEGREES[DEGREES.indexOf(degree) + 1] ?? 'Minute'
}

export function degreeLabel(label: string, degree: Degree): string {
  if (!BARE.test(label)) return label
  const digit = /^[1-5]$/.test(label)
  switch (degree) {
    case 'Cycle':
      return digit ? ROMAN[index(label)]! : label.toLowerCase()
    case 'Primary':
      return digit ? CIRCLED_NUMBER[index(label)]! : (CIRCLED_UPPER[label] ?? label)
    case 'Intermediate':
      return `(${label})`
    case 'Minor':
      return label
    case 'Minute':
      return digit ? ROMAN[index(label)]!.toLowerCase() : label.toLowerCase()
    case 'Minuette':
      return `(${digit ? ROMAN[index(label)]!.toLowerCase() : label.toLowerCase()})`
  }
}

/** "wave 3 below the end of wave 1" → "wave (3) below the end of wave (1)". "subwave 3" stays. */
export function formatWaveRefs(text: string, degree: Degree): string {
  return text.replace(
    /\bwave ([1-5]|[A-EW-Z])\b/g,
    (_, label: string) => `wave ${degreeLabel(label, degree)}`,
  )
}

/** "3 = 1.618 × 1" → "(3) = 1.618 × (1)"; "5 = 0.382 × (0→3)" → "(5) = 0.382 × (1)–(3)". */
export function formatBasis(basis: string, degree: Degree): string {
  const m = /^(\S+) = (.+?) × (.+)$/.exec(basis)
  if (!m) return formatInnerBasis(basis, degree)
  const [, label, coefficient, reference] = m as unknown as [string, string, string, string]
  const span = /^\(0→(\d)\)$/.exec(reference)
  // The triangle thrust: the widest part of that wave's triangle.
  const widest = /^widest of (\S+)$/.exec(reference)
  const ref = span
    ? `${degreeLabel('1', degree)}–${degreeLabel(span[1]!, degree)}`
    : widest
      ? `widest of ${degreeLabel(widest[1]!, degree)}`
      : degreeLabel(reference, degree)
  return `${degreeLabel(label, degree)} = ${coefficient} × ${ref}`
}

/**
 * The forms that name a wave inside another, which is written a degree lower: "4 at the end of 4
 * of 3" → "(4) at the end of 4 of (3)"; "C of 4 = 1 × A of 4" → "C of (4) = 1 × A of (4)".
 */
function formatInnerBasis(basis: string, degree: Degree): string {
  const lower = lowerDegree(degree)
  const at = /^(\S+) at the (end|start) of (?:(\S+) of )?(\S+)$/.exec(basis)
  if (at) {
    const [, label, edge, inner, outer] = at
    const of = inner ? `${degreeLabel(inner, lower)} of ` : ''
    return `${degreeLabel(label!, degree)} at the ${edge} of ${of}${degreeLabel(outer!, degree)}`
  }
  const m = /^(\S+) of (\S+) = (.+?) × (\S+) of (\S+)$/.exec(basis)
  if (!m) return basis
  const [, label, wave, coefficient, reference, other] = m as unknown as string[]
  return (
    `${degreeLabel(label!, lower)} of ${degreeLabel(wave!, degree)} = ${coefficient} × ` +
    `${degreeLabel(reference!, lower)} of ${degreeLabel(other!, degree)}`
  )
}

/** "T1 · (3) = 1.618 × (1)", with " +2" when more bases agree; "T1" with none. */
export function targetLabel(index: number, basis: readonly string[], degree: Degree): string {
  const name = `T${index + 1}`
  if (basis.length === 0) return name
  const more = basis.length > 1 ? ` +${basis.length - 1}` : ''
  return `${name} · ${formatBasis(basis[0]!, degree)}${more}`
}

export function capitalize(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1)
}
