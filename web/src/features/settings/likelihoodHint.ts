/** Counts at first showing, 2018–2024 (840): how many of 100, rounded up, had at least this share. */
const REACHED = [
  [0.05, 95],
  [0.055, 83],
  [0.06, 65],
  [0.065, 47],
  [0.07, 31],
  [0.08, 16],
  [0.09, 10],
  [0.1, 7],
  [0.12, 3],
  [0.15, 1],
  [0.165, 0],
] as const

/** What a minimum likelihood lets through, in words. Null: there is nothing to say yet. */
export function likelihoodHint(value: unknown): string | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null
  const reached = REACHED.findLast(([limit]) => limit <= value + 1e-9)
  if (!reached) return 'Nearly every count passes.'
  const n = reached[1]
  if (n === 0) return 'No count reached this from 2018 to 2024: with this value you get no plans.'
  return `At most ${n} of 100 counts reached this from 2018 to 2024.`
}
