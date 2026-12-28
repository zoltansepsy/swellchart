/** What the releases say on the chart and in their cards. Pure. */
import { ABOVE_STRIP } from '@/features/chart/overlays/bottomBand'
import type { SpotLabel } from '@/features/chart/overlays/labels/types'
import type { MarkCard } from '@/features/chart/overlays/marks'
import { placeMarks, weight, type ReleaseMark } from '@/features/context/chart/releaseMarks'
import { RELEASE_SHORT, releaseTime } from '@/features/context/releases'
import { label, type TermKey } from '@/features/help/terms'
import type { ReleaseEvent } from '@/lib/releases'

const TERM: Record<ReleaseEvent, TermKey> = {
  fomc_statement: 'fed',
  cpi: 'cpi',
  jobs_report: 'jobs',
}
const STATE: Record<ReleaseMark['state'], string> = {
  past: 'Already published',
  due: 'Due soon: moves are larger than usual around releases.',
  coming: 'Coming',
}
const NOTE = 'release:note'
export const NOTE_TEXT = 'Releases: zoom in to see them'

export const releaseId = (mark: ReleaseMark) => `release:${mark.time}`
export const releaseName = (mark: ReleaseMark) => mark.events.map((e) => label(TERM[e])).join(' · ')

export interface Where {
  x: (time: number) => number | null
  size: () => { width: number; height: number }
  /** A phone names a line by its short word rather than a dot, also next to the newest candle. */
  phone?: boolean
}

/** A name under each line, and the note that takes their place when the lines would crowd. */
export function releaseSpots(marks: readonly ReleaseMark[], where: Where): SpotLabel[] {
  // Which lines have room, once for each view: every name asks, several times in a layout. The
  // first and last release tell a view from another, and reading them costs two lookups.
  let key = ''
  let placed: ReturnType<typeof placeMarks> = null
  const inView = () => {
    const { width } = where.size()
    const first = marks[0] ? where.x(marks[0].time) : null
    const last = marks.length ? where.x(marks.at(-1)!.time) : null
    const now = `${width} ${first} ${last}`
    if (now !== key) {
      key = now
      placed = placeMarks(marks, where.x, width)
    }
    return placed
  }
  const row = (h: number) => where.size().height - ABOVE_STRIP - h
  const spots: SpotLabel[] = marks.map((mark) => ({
    id: releaseId(mark),
    text: releaseName(mark),
    short: where.phone ? mark.events.map((e) => RELEASE_SHORT[e]).join(' · ') : '•',
    shortOver: !where.phone,
    atNewest: where.phone,
    tone: mark.state === 'due' ? 'warning' : 'muted',
    look: mark.state === 'past' ? 'faded' : 'plate',
    // The more important name stays where two would touch.
    rank: 15 + weight(mark.events[0]!) / 10,
    places: (w, h) => {
      const at = inView()?.find((m) => m.time === mark.time)
      return at ? [{ x: at.x - w / 2, y: row(h) }] : []
    },
  }))
  spots.push({
    id: NOTE,
    text: NOTE_TEXT,
    tone: 'muted',
    rank: 15.4,
    places: (w, h) => {
      if (inView() !== null) return []
      const { width } = where.size()
      return [(width - w) / 2, 64, width - w - 4].map((x) => ({ x, y: row(h) }))
    },
  })
  return spots
}

export function releaseCard(
  marks: readonly ReleaseMark[],
  now: number,
  id: string,
): MarkCard | null {
  if (id === NOTE) {
    return { name: 'Releases', term: 'release', lines: ['Their lines are too close to draw here.'] }
  }
  const mark = marks.find((m) => releaseId(m) === id)
  if (!mark) return null
  const ts = new Date(mark.time * 1000).toISOString()
  const when = releaseTime({ event: mark.events[0]!, ts }, now)
  return { name: releaseName(mark), term: TERM[mark.events[0]!], lines: [when, STATE[mark.state]] }
}
