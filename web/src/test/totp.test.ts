import { describe, expect, it } from 'vitest'

import { totp } from '@/test/totp'

// RFC 6238, appendix B: the SHA-1 key "12345678901234567890" and its codes, cut to 6 digits.
const SECRET = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'

describe('totp', () => {
  it.each([
    [59, '287082'],
    [1111111109, '081804'],
    [1111111111, '050471'],
    [1234567890, '005924'],
    [2000000000, '279037'],
    [20000000000, '353130'],
  ])('gives the code of the RFC at %i s', (seconds, code) => {
    expect(totp(SECRET, seconds * 1000)).toBe(code)
  })

  it('reads a secret as apps show it, and refuses anything else', () => {
    expect(totp('gezd gnbv gy3t qojq gezd gnbv gy3t qojq====', 59_000)).toBe('287082')
    expect(() => totp('not base32!', 0)).toThrow('Not base32')
  })
})
