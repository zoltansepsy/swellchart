import { describe, expect, it } from 'vitest'

import { capText, classify } from '@/features/copilot/panel/failures'
import { ApiError } from '@/lib/api'

const failure = (error: unknown, elapsed = 0) => {
  const found = classify(error, elapsed)
  return found.outcome === 'failed' ? found.failure : found.outcome
}
const api = (status: number, detail: unknown) => failure(new ApiError(status, detail))
const resets = '2026-12-22T00:00:00Z'

describe('classify', () => {
  it('leaves the outcome open when the answer may still come', () => {
    expect(failure(new DOMException('', 'AbortError'))).toBe('unknown')
    expect(failure(new TypeError('failed'), 3_100)).toBe('unknown')
    expect(api(504, 'Gateway timeout')).toBe('unknown')
    expect(api(502, '<html>Bad gateway</html>')).toBe('unknown')
  })

  it('reads a quick network error as offline', () => {
    expect(failure(new TypeError('failed'), 2_900)).toMatchObject({ kind: 'offline', retry: true })
  })

  it('knows the daily cap and a chat in progress', () => {
    const cap = classify(new ApiError(429, { code: 'daily_cap', limit: 50, resets_at: resets }), 0)
    expect(cap).toMatchObject({
      failure: { kind: 'cap', retry: false },
      cap: { limit: 50, resets_at: resets },
    })
    expect(api(429, { code: 'chat_in_progress', message: 'Wait.' })).toEqual({
      kind: 'busy',
      message: 'Wait.',
      retry: true,
    })
  })

  it('passes on what the API says about the model service', () => {
    const off = 'The copilot is not configured on this server.'
    expect(api(503, off)).toEqual({ kind: 'unconfigured', message: off, retry: false })
    expect(api(502, 'The model service failed.')).toEqual({
      kind: 'service',
      message: 'The model service failed.',
      retry: true,
    })
    expect(api(503, 'Busy.')).toMatchObject({ kind: 'service', message: 'Busy.' })
  })

  it.each([
    [404, 'gone', true],
    [401, 'session', true],
    [403, 'session', true],
    [422, 'rejected', false],
    [500, 'service', true],
    [429, 'service', true],
  ])('maps %i to %s', (status, kind, retry) => {
    expect(api(status, 'x')).toMatchObject({ kind, retry })
  })

  it('writes the cap with the reset time', () => {
    expect(capText(5, resets)).toContain("today's 5 copilot messages")
    expect(capText(5, resets)).toContain('00:00 UTC')
  })
})
