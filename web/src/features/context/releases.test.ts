import { describe, expect, it } from 'vitest'

import {
  calendarNotes,
  dueReleases,
  durationText,
  nextPerEvent,
  warningText,
  whenText,
} from '@/features/context/releases'
import type { Release } from '@/lib/releases'
import {
  outOfDateReleases,
  quietReleases,
  RELEASES_AS_OF,
  neverReadReleases,
} from '@/test/releaseFixtures'

const NOW = Date.parse(RELEASES_AS_OF)
const MINUTE = 60_000
const cpi = (minutesAhead: number): Release => ({
  event: 'cpi',
  ts: new Date(NOW + minutesAhead * MINUTE).toISOString(),
})
const withReleases = (...releases: Release[]) => ({ ...quietReleases, releases })

describe('durations', () => {
  it.each([
    [1, '1 minute'],
    [40, '40 minutes'],
    [60, '60 minutes'],
    [80, '1 h 20 min'],
    [120, '2 h'],
  ])('%i minutes', (minutes, text) => expect(durationText(minutes)).toBe(text))
})

it.each([
  [40, 'in 40 minutes'],
  [0.5, 'in 1 minute'],
  [30 * 60, 'in 30 h'],
  [22 * 1440 + 5, 'in 22 days'],
  [0, 'due now'],
  [-0.9, 'due now'],
  [-1, 'was due 1 minute ago'],
  [-20.9, 'was due 20 minutes ago'],
])('%f minutes ahead reads "%s"', (minutes, text) => expect(whenText(cpi(minutes), NOW)).toBe(text))

describe('the warning', () => {
  it('has the window its start and not its end', () => {
    const due = (minutes: number) => dueReleases(withReleases(cpi(minutes)), NOW).length
    expect([121, 120, 0, -59, -60].map(due)).toEqual([0, 1, 1, 1, 0])
  })

  it('names the coming releases first', () => {
    const data = withReleases(cpi(-20), cpi(30), cpi(50))
    expect(dueReleases(data, NOW)).toEqual([cpi(30), cpi(50), cpi(-20)])
  })

  it('says what the worker says', () => {
    const time = expect.stringMatching(
      /^CPI in 40 minutes \(\d\d:\d\d\): moves are larger than usual around releases\.$/,
    )
    expect(warningText(cpi(40), NOW)).toEqual(time)
    expect(warningText(cpi(0), NOW)).toContain('CPI is due now (')
    expect(warningText(cpi(-20), NOW)).toContain('CPI was due 20 minutes ago (')
  })
})

it('gives the next date of each event, soonest first', () => {
  expect(nextPerEvent(quietReleases, NOW).map((r) => r.event)).toEqual([
    'jobs_report',
    'cpi',
    'fomc_statement',
  ])
})

it('says which dates may be out of date', () => {
  expect(calendarNotes(quietReleases)).toEqual([])
  expect(calendarNotes(outOfDateReleases)).toEqual([
    'Fed statement dates were last checked 3 Nov: the calendar may be out of date.',
    'No coming CPI date is stored: the calendar may be out of date.',
    'US jobs report dates have not been read yet.',
  ])
  expect(calendarNotes(neverReadReleases)).toHaveLength(3)
})

it('says when dates from a saved page run out', () => {
  const data = {
    ...quietReleases,
    sources: [
      { event: 'cpi' as const, read_at: RELEASES_AS_OF, out_of_date: 'running_out' as const },
    ],
  }
  expect(calendarNotes(data)).toEqual([
    'CPI dates are stored for less than 45 days ahead: the calendar may be out of date.',
  ])
})
