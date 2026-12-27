/**
 * What the app says about releases. Pure. The sentences are those of
 * backend/src/swellchart/releases/text.py: change both together.
 */
import { formatClock } from '@/lib/format'
import type { Release, ReleaseEvent, Releases } from '@/lib/releases'

export const RELEASE_NAMES: Record<ReleaseEvent, string> = {
  fomc_statement: 'Fed statement',
  cpi: 'CPI',
  jobs_report: 'US jobs report',
}

export const RELEASE_SHORT: Record<ReleaseEvent, string> = {
  fomc_statement: 'Fed',
  cpi: 'CPI',
  jobs_report: 'Jobs',
}

const MINUTE = 60_000
const EVENTS: readonly ReleaseEvent[] = ['fomc_statement', 'cpi', 'jobs_report']

/** "1 minute", "60 minutes", "1 h 20 min", "2 h". */
export function durationText(minutes: number): string {
  if (minutes <= 60) return minutes === 1 ? '1 minute' : `${minutes} minutes`
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  return rest ? `${hours} h ${rest} min` : `${hours} h`
}

/** "in 40 minutes", "in 22 days", "due now", "was due 20 minutes ago". */
export function whenText(release: Release, now: number): string {
  const ahead = Date.parse(release.ts) - now
  if (ahead > 0) {
    const minutes = Math.ceil(ahead / MINUTE)
    return minutes >= 2 * 1440
      ? `in ${Math.floor(minutes / 1440)} days`
      : `in ${durationText(minutes)}`
  }
  const past = Math.floor(-ahead / MINUTE)
  return past < 1 ? 'due now' : `was due ${durationText(past)} ago`
}

/** Whether `now` is in the release's warning window: its start included, its end not. */
export function isDue(data: Releases, release: Release, now: number): boolean {
  const ts = Date.parse(release.ts)
  return (
    ts - data.warn_before_minutes * MINUTE <= now && now < ts + data.warn_after_minutes * MINUTE
  )
}

/** The releases to warn about, the coming ones first. */
export function dueReleases(data: Releases, now: number): Release[] {
  const past = (r: Release) => Number(Date.parse(r.ts) <= now)
  return data.releases
    .filter((r) => isDue(data, r, now))
    .sort((a, b) => past(a) - past(b) || Date.parse(a.ts) - Date.parse(b.ts))
}

/** The first release after `now` of each event, soonest first. */
export function nextPerEvent(data: Releases, now: number): Release[] {
  return EVENTS.map((event) =>
    data.releases.find((r) => r.event === event && Date.parse(r.ts) > now),
  )
    .filter((r) => r !== undefined)
    .sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts))
}

/** The local time of a release, with its date on another day. */
export const releaseTime = (release: Release, now: number): string =>
  formatClock(release.ts, new Date(now))

/** The zone a release's local time is written in: "CET", "GMT+1". */
export function zoneName(iso: string, timeZone?: string): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return ''
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone,
    timeZoneName: 'short',
  }).formatToParts(date)
  return parts.find((p) => p.type === 'timeZoneName')?.value ?? ''
}

export function warningText(release: Release, now: number): string {
  const name = RELEASE_NAMES[release.event]
  const when = whenText(release, now).replace('due now', 'is due now')
  return `${name} ${when} (${releaseTime(release, now)}): moves are larger than usual around releases.`
}

/** One line for each event whose dates may be out of date. */
export function calendarNotes(data: Releases): string[] {
  return data.sources.flatMap(({ event, read_at, out_of_date }) => {
    const name = RELEASE_NAMES[event]
    if (out_of_date === 'never_read') return [`${name} dates have not been read yet.`]
    if (out_of_date === 'no_future')
      return [`No coming ${name} date is stored: the calendar may be out of date.`]
    if (out_of_date === 'running_out')
      return [
        `${name} dates are stored for less than 45 days ahead: the calendar may be out of date.`,
      ]
    if (out_of_date === 'old' && read_at) {
      const day = new Intl.DateTimeFormat('en-GB', { day: 'numeric', month: 'short' }).format(
        new Date(read_at),
      )
      return [`${name} dates were last checked ${day}: the calendar may be out of date.`]
    }
    return []
  })
}
