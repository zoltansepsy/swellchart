import { SCORE_LABELS } from '@/features/help/scoreLabels'
import { capitalize } from '@/features/scenarios/notation'

export interface BreakdownRow {
  key: string
  label: string
  /** The method's own term, for the hint. */
  technical?: string
  value: number
}

/** The engine's order (#19), then #22's; unknown keys go last, alphabetically. */
const ORDER = new Map(Object.keys(SCORE_LABELS).map((key, i) => [key, i]))

function humanise(key: string): string {
  return capitalize(key.replace(/^penalty_/, '').replaceAll('_', ' '))
}

/** A guideline's name, e.g. for the weights of a calibration. */
export const guidelineLabel = (key: string) =>
  SCORE_LABELS[key]?.label ??
  (key.startsWith('penalty_') ? `Taken off: ${humanise(key).toLowerCase()}` : humanise(key))

const isPenalty = (key: string) => key.startsWith('penalty_') || key === 'soft_invalidation'

export function breakdownRows(b: Record<string, number>): {
  guidelines: BreakdownRow[]
  penalties: BreakdownRow[]
} {
  const guidelines: BreakdownRow[] = []
  const penalties: BreakdownRow[] = []
  for (const key of Object.keys(b).sort()) {
    const row = {
      key,
      label: guidelineLabel(key),
      technical: SCORE_LABELS[key]?.technical,
      value: b[key]!,
    }
    if (isPenalty(key)) penalties.push(row)
    else guidelines.push(row)
  }
  guidelines.sort(
    (a, c) =>
      (ORDER.get(a.key) ?? Infinity) - (ORDER.get(c.key) ?? Infinity) || a.key.localeCompare(c.key),
  )
  return { guidelines, penalties }
}
