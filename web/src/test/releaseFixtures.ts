/**
 * Release calendars for tests and stories. Every date is made up. `as_of` is the visual tests' fixed
 * clock.
 */
import type { Release, ReleaseEvent, Releases } from '@/lib/releases'

export const RELEASES_AS_OF = '2026-12-21T15:00:00Z'
const EVENTS: ReleaseEvent[] = ['fomc_statement', 'cpi', 'jobs_report']

const sources = EVENTS.map((event) => ({
  event,
  read_at: '2026-12-20T06:20:00Z',
  out_of_date: null,
}))

const release = (event: ReleaseEvent, ts: string): Release => ({ event, ts })

const listed: Release[] = [
  release('jobs_report', '2026-12-04T13:30:00Z'),
  release('cpi', '2026-12-10T13:30:00Z'),
  release('fomc_statement', '2026-12-09T19:00:00Z'),
  release('jobs_report', '2027-01-08T13:30:00Z'),
  release('cpi', '2027-01-13T13:30:00Z'),
  release('fomc_statement', '2027-01-27T19:00:00Z'),
].sort((a, b) => a.ts.localeCompare(b.ts))

/** Nothing is near. */
export const quietReleases: Releases = {
  as_of: RELEASES_AS_OF,
  releases: listed,
  warn_before_minutes: 120,
  warn_after_minutes: 60,
  sources,
}

/** A CPI release 40 minutes ahead. */
export const dueSoonReleases: Releases = {
  ...quietReleases,
  releases: [...listed, release('cpi', '2026-12-21T15:40:00Z')].sort((a, b) =>
    a.ts.localeCompare(b.ts),
  ),
}

export const outOfDateReleases: Releases = {
  ...quietReleases,
  releases: listed.filter((r) => r.event === 'fomc_statement'),
  sources: [
    { event: 'fomc_statement', read_at: '2026-11-03T06:20:00Z', out_of_date: 'old' },
    { event: 'cpi', read_at: '2026-12-20T06:20:00Z', out_of_date: 'no_future' },
    { event: 'jobs_report', read_at: null, out_of_date: 'never_read' },
  ],
}

export const neverReadReleases: Releases = {
  ...quietReleases,
  releases: [],
  sources: EVENTS.map((event) => ({ event, read_at: null, out_of_date: 'never_read' as const })),
}
