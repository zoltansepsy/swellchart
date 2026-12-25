/**
 * The US release calendar (GET /releases): context beside the analysis, never a signal. Mirrors
 * backend/src/swellchart/api/releases.py; change both together.
 */
import { api } from '@/lib/api'

export type ReleaseEvent = 'fomc_statement' | 'cpi' | 'jobs_report'

export interface Release {
  event: ReleaseEvent
  /** When it is due. */
  ts: string
}

export interface ReleaseSource {
  event: ReleaseEvent
  read_at: string | null
  out_of_date: 'never_read' | 'no_future' | 'running_out' | 'old' | null
}

export interface Releases {
  /** The server's time: the app counts from it. */
  as_of: string
  /** Oldest first: the last 400 days and everything ahead. */
  releases: Release[]
  warn_before_minutes: number
  warn_after_minutes: number
  sources: ReleaseSource[]
}

export const fetchReleases = (signal?: AbortSignal) => api<Releases>('/releases', { signal })
