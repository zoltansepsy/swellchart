import { describe, expect, it } from 'vitest'

import { placeMarks, releaseMarks, type ReleaseMark } from '@/features/context/chart/releaseMarks'
import { dueSoonReleases, quietReleases, RELEASES_AS_OF } from '@/test/releaseFixtures'

const NOW = Date.parse(RELEASES_AS_OF)
const mark = (time: number): ReleaseMark => ({ time, label: 'CPI', state: 'coming' })
const width = (text: string) => text.length * 6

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
    expect(releaseMarks(data, NOW).map((m) => m.label)).toEqual(['CPI · Jobs'])
  })

  it('are left out of view, and all of them when zoomed far out', () => {
    const at = (time: number) => time
    expect(placeMarks([mark(-1), mark(50), mark(101)], at, 100, width).map((p) => p.x)).toEqual([
      50,
    ])
    const many = Array.from({ length: 4 }, (_, i) => mark(i * 25))
    expect(placeMarks(many, at, 100, width)).toEqual([])
  })

  it('are left out when they crowd a part of a wide chart', () => {
    const at = (time: number) => time
    const crowded = Array.from({ length: 35 }, (_, i) => mark(900 + i * 11))
    expect(placeMarks(crowded, at, 1290, width)).toEqual([])
    const spread = Array.from({ length: 4 }, (_, i) => mark(900 + i * 32))
    expect(placeMarks(spread, at, 1290, width)).toHaveLength(4)
    expect(placeMarks([mark(900), mark(906)], at, 1290, width)).toHaveLength(2)
  })

  it('are named only where the name does not touch the one before', () => {
    const placed = placeMarks([mark(10), mark(20), mark(100)], (t) => t, 200, width)
    expect(placed.map((p) => p.label)).toEqual(['CPI', null, 'CPI'])
  })
})
