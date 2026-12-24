import { describe, expect, it } from 'vitest'

import type { AccountReason, AccountStatus } from '@/lib/account'
import { connected, connection } from '@/test/accountFixtures'
import { isOld, positionOld, readLongAgo, serverNow, syncOutage } from './freshness'
import { statusText } from './statusText'

const REASONS: AccountReason[] = [
  'not_read_only',
  'third_party_key',
  'can_withdraw',
  'ip_not_bound',
  'sealing_key_changed',
  'key_rejected',
  'key_expired',
  'ip_mismatch',
  'missing_permission',
  'not_unified',
  'restricted',
  'rate_limited',
  'unavailable',
  'clock',
  'unexpected_answer',
  'relay_down',
]
const STATUSES: AccountStatus[] = ['checking', 'ok', 'failing', 'blocked', 'stopped']

describe('statusText', () => {
  it.each(STATUSES)('has a title and a text for %s', (status) => {
    const said = statusText(connection({ status }), Date.now())
    expect(said.title).not.toBe('')
    expect(said.text).not.toBe('')
    expect(said.action === null).toBe(status === 'ok' || status === 'checking')
  })

  it.each(REASONS)('says what to do about %s', (reason) => {
    for (const status of ['failing', 'blocked', 'stopped'] as const) {
      const said = statusText(connection({ status, reason }), Date.now())
      const plain = statusText(connection({ status }), Date.now())
      expect(said.title).toBe(plain.title)
      expect(said.text).not.toBe(plain.text)
      expect(said.action).toBeTruthy()
    }
  })

  it.each(['not_read_only', 'can_withdraw'] as const)('%s: delete the key now', (reason) => {
    const said = statusText(connection({ status: 'stopped', reason }), Date.now())
    expect(said.action).toContain('Delete this key at Bybit now')
  })

  it.each(['failing', 'blocked', 'stopped'] as const)(
    'falls back to the sentence of %s for a reason it does not know',
    (status) => {
      const unknown = connection({ status, reason: 'constructor' as AccountReason })
      expect(statusText(unknown, Date.now())).toEqual(
        statusText(connection({ status }), Date.now()),
      )
    },
  )

  it('reads an unknown status as failing', () => {
    const said = statusText(connection({ status: 'paused' as AccountStatus }), Date.now())
    expect(said.title).toBe('Sync failing')
  })

  it('says a connection is old, and ignores a reason once it is ok', () => {
    expect(statusText(connection({ stale: true }), Date.now()).title).toBe(
      'Connected, but not up to date',
    )
    expect(statusText(connection({ reason: 'unavailable' }), Date.now()).title).toBe('Connected')
  })

  it('says a check takes longer after three minutes', () => {
    const now = Date.now()
    const saved = (ms: number) =>
      connection({ status: 'checking', key_saved_at: new Date(now - ms).toISOString() })
    expect(statusText(saved(179_000), now).title).toBe('Checking the key')
    expect(statusText(saved(180_000), now).title).toBe('Still checking the key')
  })
})

describe('readLongAgo and syncOutage', () => {
  const at = Date.parse('2026-12-23T10:00:00Z')
  const read = (ms: number) => new Date(at - ms).toISOString()

  it('counts 15 minutes as new, and a second more as long ago', () => {
    expect(readLongAgo(read(15 * 60_000), at)).toBe(false)
    expect(readLongAgo(read(15 * 60_000 + 1000), at)).toBe(true)
    expect(readLongAgo(null, at)).toBe(true)
    expect(isOld(connection({ last_sync_at: read(60_000) }), at)).toBe(false)
  })

  it('is an outage when a read account is not being read, but not while a new key is checked', () => {
    const c = (changes: Parameters<typeof connection>[0]) =>
      connection({ last_sync_at: read(60_000), ...changes })
    expect(syncOutage(c({}), at)).toBe(false)
    expect(syncOutage(c({ status: 'failing', stale: true }), at)).toBe(true)
    expect(syncOutage(c({ last_sync_at: read(16 * 60_000) }), at)).toBe(true)
    expect(syncOutage(c({ status: 'checking', stale: true }), at)).toBe(false)
    expect(syncOutage(c({ status: 'failing', stale: true, last_sync_at: null }), at)).toBe(false)
  })

  it("takes the server's time plus what passed since its answer, not the device's clock", () => {
    const account = { ...connected(), as_of: '2026-12-23T10:00:00Z' }
    // The device is a day off: only the minute since the answer counts.
    const updated = Date.parse('2026-12-24T10:00:00Z')
    expect(serverNow(account, updated, updated + 60_000)).toBe(at + 60_000)
    expect(serverNow(account, updated, updated - 5_000)).toBe(at)
    expect(serverNow(connected(), updated, updated + 60_000)).toBe(updated + 60_000)
  })
})

describe('positionOld', () => {
  const now = Date.parse('2026-12-23T10:00:00Z')

  it('is old after 15 minutes, or when the server says so', () => {
    expect(positionOld('2026-12-23T09:46:00Z', now)).toBe(false)
    expect(positionOld('2026-12-23T09:44:00Z', now)).toBe(true)
    expect(positionOld('2026-12-23T09:59:00Z', now, true)).toBe(true)
  })
})
