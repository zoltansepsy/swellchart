import { ApiError } from '@/lib/api'

/** A title and a sentence for an error card (spec: UX quality bar, designed error states). */
export function describeError(error: unknown): { title: string; detail: string } {
  if (error instanceof ApiError) {
    const message = typeof error.detail === 'string' ? error.detail : error.message
    if (error.status === 501) return { title: 'Not built yet', detail: message }
    if (error.status === 401)
      return { title: 'Your session has ended', detail: 'Sign in again to continue.' }
    if (error.status === 403)
      return { title: 'No access', detail: 'Your account is not allowed to see this.' }
    return { title: 'Something went wrong', detail: message }
  }
  if (error instanceof TypeError)
    return { title: 'The API did not answer', detail: 'Check your connection and try again.' }
  return { title: 'Something went wrong', detail: 'Try again in a moment.' }
}

/** Retry network errors and gateway errors up to twice; any other API error is final. */
export function shouldRetry(failureCount: number, error: unknown): boolean {
  if (failureCount >= 2) return false
  if (!(error instanceof ApiError)) return true
  return error.status === 502 || error.status === 503 || error.status === 504
}
