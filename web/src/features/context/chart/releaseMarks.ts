/** Where the release marks go on the chart. Pure. */
import { isDue, RELEASE_SHORT } from '@/features/context/releases'
import type { Releases } from '@/lib/releases'

export interface ReleaseMark {
  /** Seconds, as the chart counts time. */
  time: number
  /** "CPI", or "CPI · Jobs" for two at one time. */
  label: string
  state: 'past' | 'due' | 'coming'
}

export interface PlacedMark {
  x: number
  label: string | null
  state: ReleaseMark['state']
}

/** Closer than this on average, more than two marks would hide the candles. */
const MIN_SPACING = 32

export function releaseMarks(data: Releases, now: number): ReleaseMark[] {
  const marks = new Map<number, ReleaseMark>()
  for (const release of data.releases) {
    const ms = Date.parse(release.ts)
    const time = ms / 1000
    const label = RELEASE_SHORT[release.event]
    const same = marks.get(time)
    if (same) same.label = `${same.label} · ${label}`
    else {
      const state = isDue(data, release, now) ? 'due' : ms <= now ? 'past' : 'coming'
      marks.set(time, { time, label, state })
    }
  }
  return [...marks.values()].sort((a, b) => a.time - b.time)
}

/**
 * The marks in view, left to right: none when three or more are less than `MIN_SPACING` pixels
 * apart on average, over the space they take, and a label only where it does not touch the one
 * before it. Two close ones (a Fed statement and CPI a day apart) hide nothing and stay.
 */
export function placeMarks(
  marks: readonly ReleaseMark[],
  toX: (time: number) => number | null,
  width: number,
  textWidth: (text: string) => number,
): PlacedMark[] {
  const inView = marks.flatMap((m) => {
    const x = toX(m.time)
    return x === null || x < 0 || x > width ? [] : [{ x, label: m.label, state: m.state }]
  })
  const gaps = inView.length - 1
  if (gaps > 1 && (inView[gaps]!.x - inView[0]!.x) / gaps < MIN_SPACING) return []
  let taken = -Infinity
  return inView.map(({ x, label, state }) => {
    const half = textWidth(label) / 2
    if (x - half <= taken) return { x, label: null, state }
    taken = x + half + 4
    return { x, label, state }
  })
}
