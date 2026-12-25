/**
 * Counts first shown with an open target, 2018–2024 (3,902, engine 0.6.0): how many of 100, rounded
 * up, had at least this share.
 */
const REACHED = [
  [0.05, 97],
  [0.055, 93],
  [0.06, 88],
  [0.065, 81],
  [0.07, 74],
  [0.08, 60],
  [0.09, 48],
  [0.1, 39],
  [0.12, 26],
  [0.15, 15],
  [0.18, 9],
  [0.2, 6],
  [0.25, 2],
  [0.3, 1],
  [0.45, 0],
] as const

/**
 * How many counts had a minimum likelihood when first shown. The planner reads it later, when a
 * setup appears, and by then it can be higher: the text promises nothing. Null: nothing to say.
 */
export function likelihoodHint(value: unknown): string | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  const reached = REACHED.findLast(([limit]) => limit <= value + 1e-9)
  if (!reached) return 'Nearly every count passes.'
  const n = reached[1]
  if (n === 0)
    return 'No count had this when first shown from 2018 to 2024: expect few plans or none.'
  return `When first shown, at most ${n} of 100 counts had this (2018 to 2024).`
}
