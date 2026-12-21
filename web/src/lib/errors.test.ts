import { describe, expect, it } from 'vitest'

import { ApiError } from '@/lib/api'
import { describeError, shouldRetry } from '@/lib/errors'

describe('describeError', () => {
  it('names the common cases', () => {
    expect(describeError(new ApiError(501, 'Arrives with M1')).title).toBe('Not built yet')
    expect(describeError(new ApiError(501, 'Arrives with M1')).detail).toBe('Arrives with M1')
    expect(describeError(new ApiError(401, 'x')).title).toBe('Your session has ended')
    expect(describeError(new ApiError(403, 'x')).title).toBe('No access')
    expect(describeError(new ApiError(500, 'Boom')).detail).toBe('Boom')
    expect(describeError(new TypeError('Failed to fetch')).title).toBe('The API did not answer')
    expect(describeError('?').title).toBe('Something went wrong')
  })
})

describe('shouldRetry', () => {
  it('retries network and gateway errors twice', () => {
    expect(shouldRetry(0, new TypeError('x'))).toBe(true)
    expect(shouldRetry(1, new ApiError(503, 'x'))).toBe(true)
    expect(shouldRetry(2, new TypeError('x'))).toBe(false)
  })
  it('does not retry other API errors', () => {
    for (const status of [401, 403, 404, 500, 501]) {
      expect(shouldRetry(0, new ApiError(status, 'x'))).toBe(false)
    }
  })
})
