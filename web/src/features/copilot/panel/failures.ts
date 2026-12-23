import { ApiError } from '@/lib/api'
import { describeError } from '@/lib/errors'
import type { Failure } from '@/stores/copilot'

/** A send that failed this long after it left may well have reached the server. */
export const QUICK_FAIL_MS = 3_000

export const LOST_CONTACT =
  'Lost contact while waiting. The copilot may still be answering, so the app keeps checking.'

export type Classified =
  | { outcome: 'unknown' }
  | { outcome: 'failed'; failure: Failure; cap?: { limit: number; resets_at: string } }

/** The reset time in the reader's own zone, unless that zone is UTC. */
export function capText(limit: number, resetsAt: string): string {
  const at = new Date(resetsAt)
  const local =
    Number.isNaN(at.getTime()) || at.getTimezoneOffset() === 0
      ? ''
      : ` (${new Intl.DateTimeFormat('en-GB', { hour: '2-digit', minute: '2-digit' }).format(at)} your time)`
  return `You have used today's ${limit} copilot messages. The count resets at 00:00 UTC${local}.`
}

/** A sentence the API wrote, not a proxy's error page. */
function fromApi(detail: unknown): detail is string {
  return typeof detail === 'string' && detail.length <= 300 && !detail.includes('<')
}

function capDetail(detail: unknown) {
  if (typeof detail !== 'object' || detail === null) return null
  return detail as { code?: string; message?: string; limit?: number; resets_at?: string }
}

const failed = (kind: Failure['kind'], message: string, retry: boolean): Classified => ({
  outcome: 'failed',
  failure: { kind, message, retry },
})

const GENERIC = 'The copilot failed to answer. Try again.'

/** What a failed send means: an outcome nobody knows yet, or a failure with its words. */
export function classify(error: unknown, elapsedMs: number): Classified {
  if (error instanceof DOMException && error.name === 'AbortError') return { outcome: 'unknown' }
  if (error instanceof TypeError) {
    return elapsedMs >= QUICK_FAIL_MS
      ? { outcome: 'unknown' }
      : failed('offline', 'The API did not answer. Check your connection and try again.', true)
  }
  if (!(error instanceof ApiError)) return failed('service', GENERIC, true)
  const { status, detail } = error
  if (status === 504 || (status === 502 && !fromApi(detail))) return { outcome: 'unknown' }
  const coded = capDetail(detail)
  if (status === 429 && coded?.code === 'daily_cap') {
    const cap = { limit: coded.limit ?? 0, resets_at: coded.resets_at ?? '' }
    return {
      outcome: 'failed',
      failure: { kind: 'cap', message: capText(cap.limit, cap.resets_at), retry: false },
      cap,
    }
  }
  // Sent twice: the first is still being answered.
  if (status === 409 && coded?.code === 'answer_in_progress') return { outcome: 'unknown' }
  if (status === 429 && coded?.code === 'chat_in_progress') {
    return failed('busy', coded.message ?? GENERIC, true)
  }
  if (status === 503 && fromApi(detail) && /not configured/i.test(detail)) {
    return failed('unconfigured', detail, false)
  }
  if ((status === 502 || status === 503) && fromApi(detail)) return failed('service', detail, true)
  if (status === 404) {
    return failed('gone', 'This conversation was deleted. Ask again to start a new one.', true)
  }
  if (status === 401 || status === 403) {
    return failed('session', describeError(error).detail, true)
  }
  if (status === 422) {
    return failed('rejected', 'The question could not be sent. Change it and try again.', false)
  }
  return failed('service', GENERIC, true)
}
