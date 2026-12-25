import { capitalize } from '@/features/scenarios/notation'

export interface BreakdownRow {
  key: string
  label: string
  value: number
}

/** Guidelines in the engine's order (#19), then #22's; unknown keys go last, alphabetically. */
const GUIDELINES: [string, string][] = [
  ['w2_retrace', 'Wave 2 retracement'],
  ['w3_extension', 'Wave 3 extension'],
  ['w4_retrace', 'Wave 4 retracement'],
  ['w5_length', 'Wave 5 length'],
  ['alternation', 'Alternation of 2 and 4'],
  ['channel', 'Channel'],
  ['momentum', 'Momentum'],
  ['volume', 'Volume'],
  ['zigzag_b_retrace', 'Zigzag B retracement'],
  ['zigzag_c_vs_a', 'Zigzag C vs A'],
  ['flat_b_retrace', 'Flat B retracement'],
  ['flat_c_vs_a', 'Flat C vs A'],
  ['subdivision', 'Subwave structure'],
  ['fit_with_parent', 'Fit with the larger count'],
  ['gap_confluence', 'Gap confluence'],
  ['triangle_legs', 'Triangle legs'],
  ['diagonal_retrace', 'Diagonal waves 2 and 4'],
  ['combination_legs', 'Combination legs'],
]
const PENALTIES: Record<string, string> = {
  penalty_running_flat: 'Running flat',
  penalty_unresolved_subwaves: 'Unresolved subwaves',
  penalty_oversized_wave: 'Wave too large for its degree',
  soft_invalidation: 'Soft invalidation',
}
const ORDER = new Map(GUIDELINES.map(([key], i) => [key, i]))
const LABELS = new Map(GUIDELINES)

function humanise(key: string): string {
  return capitalize(key.replace(/^penalty_/, '').replaceAll('_', ' '))
}

/** A guideline's name, e.g. for the weights of a calibration. */
export const guidelineLabel = (key: string) => LABELS.get(key) ?? humanise(key)

const isPenalty = (key: string) => key.startsWith('penalty_') || key === 'soft_invalidation'

export function breakdownRows(b: Record<string, number>): {
  guidelines: BreakdownRow[]
  penalties: BreakdownRow[]
} {
  const guidelines: BreakdownRow[] = []
  const penalties: BreakdownRow[] = []
  for (const key of Object.keys(b).sort()) {
    const value = b[key]!
    if (isPenalty(key)) penalties.push({ key, label: PENALTIES[key] ?? humanise(key), value })
    else guidelines.push({ key, label: LABELS.get(key) ?? humanise(key), value })
  }
  guidelines.sort(
    (a, c) =>
      (ORDER.get(a.key) ?? Infinity) - (ORDER.get(c.key) ?? Infinity) || a.key.localeCompare(c.key),
  )
  return { guidelines, penalties }
}
