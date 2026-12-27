import { describe, expect, it } from 'vitest'

import { placeMarks, releaseMarks, type ReleaseMark } from '@/features/context/chart/releaseMarks'
import { dueSoonReleases, quietReleases, RELEASES_AS_OF } from '@/test/releaseFixtures'

const NOW = Date.parse(RELEASES_AS_OF)
const mark = (time: number): ReleaseMark => ({ time, events: ['cpi'], state: 'coming' })

describe('release marks', () => {
  it('are in time order and say whether each is past, close or coming', () => {
    const marks = releaseMarks(dueSoonReleases, NOW)
    expect(marks.map((m) => m.state)).toEqual([
      'past',
      'past',
      'past',
      'due',
      'coming',
      'coming',
      'coming',
    ])
    expect(marks.map((m) => m.time)).toEqual([...marks.map((m) => m.time)].sort())
  })

  it('share a mark for two releases at one time', () => {
    const ts = '2027-01-13T13:30:00Z'
    const data = {
      ...quietReleases,
      releases: [
        { event: 'cpi' as const, ts },
        { event: 'jobs_report' as const, ts },
      ],
    }
    expect(releaseMarks(data, NOW).map((m) => m.events)).toEqual([['cpi', 'jobs_report']])
  })

  it('are left out of view, and all of them when zoomed far out', () => {
    const at = (time: number) => time
    expect(placeMarks([mark(-1), mark(50), mark(101)], at, 100)!.map((p) => p.x)).toEqual([50])
    const many = Array.from({ length: 6 }, (_, i) => mark(i * 20))
    expect(placeMarks(many, at, 100)).toBeNull()
  })

  it('are left out when they crowd a part of a wide chart', () => {
    const at = (time: number) => time
    const crowded = Array.from({ length: 35 }, (_, i) => mark(900 + i * 11))
    expect(placeMarks(crowded, at, 1290)).toBeNull()
    const spread = Array.from({ length: 4 }, (_, i) => mark(900 + i * 24))
    expect(placeMarks(spread, at, 1290)).toHaveLength(4)
    expect(placeMarks([mark(900), mark(906)], at, 1290)).toHaveLength(2)
  })
})
