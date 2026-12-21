import { ApiError } from '@/lib/api'
import { describeError } from '@/lib/errors'

/** A sentence for a failed save: the API's own message when it gave one. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    const { detail } = error
    if (typeof detail === 'string' && error.status !== 401 && error.status !== 403) return detail
    if (
      typeof detail === 'object' &&
      detail !== null &&
      'message' in detail &&
      typeof detail.message === 'string'
    )
      return detail.message
  }
  return describeError(error).detail
}
