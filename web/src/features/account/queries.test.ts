import { describe, expect, it } from 'vitest'

import { ago, connected, firstCheck, notConnected } from '@/test/accountFixtures'
import { accountInterval } from './queries'

describe('accountInterval', () => {
  it('asks nothing without an account', () => {
    expect(accountInterval(undefined, Date.now())).toBe(false)
    expect(accountInterval(notConnected, Date.now())).toBe(false)
  })

  it('asks often while a new key is checked, then less often', () => {
    expect(accountInterval(firstCheck(), Date.now())).toBe(3_000)
    expect(accountInterval(firstCheck({ key_saved_at: ago(180_000) }), Date.now())).toBe(15_000)
  })

  it.each(['ok', 'failing', 'blocked', 'stopped'] as const)(
    'asks every minute when %s',
    (status) => {
      expect(accountInterval(connected({ status }), Date.now())).toBe(60_000)
    },
  )
})
