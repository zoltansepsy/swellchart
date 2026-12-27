/** Where the release marks go on the chart. Pure. */
import { isDue } from '@/features/context/releases'
import type { ReleaseEvent, Releases } from '@/lib/releases'

/** The more important first: where names would touch, the earlier one stays. */
const BY_WEIGHT: readonly ReleaseEvent[] = ['fomc_statement', 'cpi', 'jobs_report']
export const weight = (event: ReleaseEvent) => BY_WEIGHT.indexOf(event)

export interface ReleaseMark {
  /** Seconds, as the chart counts time. */
  time: number
  /** One, or two at one time; the more important first. */
  events: ReleaseEvent[]
  state: 'past' | 'due' | 'coming'
}

export interface PlacedMark {
  time: number
  x: number
  state: ReleaseMark['state']
}

/** Closer than this on average, more than two lines would hide the candles. */
export const MIN_SPACING = 24

export function releaseMarks(data: Releases, now: number): ReleaseMark[] {
  const marks = new Map<number, ReleaseMark>()
  for (const release of data.releases) {
    const ms = Date.parse(release.ts)
    const time = ms / 1000
    const same = marks.get(time)
    if (same) same.events = [...same.events, release.event].sort((a, b) => weight(a) - weight(b))
    else {
      const state = isDue(data, release, now) ? 'due' : ms <= now ? 'past' : 'coming'
      marks.set(time, { time, events: [release.event], state })
    }
  }
  return [...marks.values()].sort((a, b) => a.time - b.time)
}

/**
 * The marks in view, left to right. Null: three or more are less than `MIN_SPACING` pixels apart
 * on average, over the space they take, so none is drawn and a note says why. Two close ones (a
 * Fed statement and CPI a day apart) hide nothing and stay.
 */
export function placeMarks(
  marks: readonly ReleaseMark[],
  toX: (time: number) => number | null,
  width: number,
): PlacedMark[] | null {
  const inView = marks.flatMap(({ time, state }) => {
    const x = toX(time)
    return x === null || x < 0 || x > width ? [] : [{ time, x, state }]
  })
  const gaps = inView.length - 1
  if (gaps > 1 && (inView[gaps]!.x - inView[0]!.x) / gaps < MIN_SPACING) return null
  return inView
}
