import { degreeLabel } from '@/features/scenarios/notation'
import type { Degree, TimeWindow } from '@/lib/contract'

export const NO_WINDOW = 'No time window: no finished wave to compare with.'
export const WINDOW_NOTE =
  "Time windows are estimates from how long the count's own waves took, not a promise."

function day(date: Date, year: boolean, timeZone: string | undefined): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    year: year ? 'numeric' : undefined,
  }).format(date)
}

const yearOf = (date: Date, timeZone: string | undefined) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, year: 'numeric' }).format(date)

/**
 * "12 Mar – 4 Aug 2026, most likely around 8 May (0.618–1.618 × wave (1))", or once past "The
 * time window ended on 4 Aug 2026." A date carries its year only where it differs from the end's.
 */
export function windowText(
  window: TimeWindow,
  degree: Degree,
  now: Date = new Date(),
  timeZone?: string,
): string {
  const start = new Date(window.start)
  const likely = new Date(window.likely)
  const end = new Date(window.end)
  if (now.getTime() > end.getTime()) return `The time window ended on ${day(end, true, timeZone)}.`
  const year = yearOf(end, timeZone)
  const short = (d: Date) => day(d, yearOf(d, timeZone) !== year, timeZone)
  return (
    `${short(start)} – ${day(end, true, timeZone)}, most likely around ${short(likely)} ` +
    `(0.618–1.618 × wave ${degreeLabel(window.basis, degree)})`
  )
}
