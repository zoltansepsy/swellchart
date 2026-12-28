/**
 * The phone chart's warning row: two lines of words above the chart. Pure: the order is the
 * caller's (worst first), and `fits` says whether a text stands whole on one line.
 */
export interface WarningRow {
  first: string
  /** The warnings and notes on the second line, then what is counted in words. */
  second: string[]
  more: string | null
}

const counted = (warnings: number, notes: number): string | null => {
  // Warnings are never counted among notes.
  const words = (n: number, one: string) => `${n} more ${one}${n === 1 ? '' : 's'}`
  if (warnings > 0) return words(warnings, 'warning')
  return notes > 0 ? words(notes, 'note') : null
}

/** null when there is nothing to say: the row is then not there. */
export function warningRow(
  warnings: readonly string[],
  notes: readonly string[],
  fits: (line: string) => boolean,
): WarningRow | null {
  const all = [...warnings, ...notes]
  const [first, ...rest] = all
  if (first === undefined) return null
  const warningsAfter = (shown: number) => Math.max(0, warnings.length - 1 - shown)
  const notesAfter = (shown: number) => rest.length - shown - warningsAfter(shown)
  const line = (n: number) =>
    [...rest.slice(0, n), counted(warningsAfter(n), notesAfter(n))].filter(Boolean).join(' · ')
  // The next one always stands; more only while they fit whole beside the count of the others.
  let shown = rest.length
  while (shown > 1 && !fits(line(shown))) shown--
  return {
    first,
    second: rest.slice(0, shown),
    more: counted(warningsAfter(shown), notesAfter(shown)),
  }
}
