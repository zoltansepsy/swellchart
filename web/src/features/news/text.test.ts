import { describe, expect, it } from 'vitest'

import { dayHeading, externalHref, listedAs, sourceNote } from '@/features/news/text'
import { AS_OF, newsHeadlines, source } from '@/test/newsFixtures'

const now = new Date(AS_OF)

describe('externalHref', () => {
  it('lets only web addresses through', () => {
    expect(externalHref('https://example.com/a')).toBe('https://example.com/a')
    expect(externalHref('HTTP://example.com/a')).toBe('http://example.com/a')
    for (const bad of [
      'javascript:alert(1)',
      ' JavaScript:alert(1)',
      'data:text/html,x',
      '//example.com',
      '/news',
      '',
    ]) {
      expect(externalHref(bad)).toBeNull()
    }
  })
})

describe('sourceNote', () => {
  const note = (over: Parameters<typeof source>[1]) => sourceNote(source('sec', over), now)

  it('says nothing about a source that is read', () => {
    expect(note({})).toBeNull()
  })

  it('names a source that was never read, with the reason', () => {
    expect(note({ trouble: 'never_read', read_at: null })).toBe('SEC: not read yet.')
    expect(note({ trouble: 'never_read', read_at: null, error: 'refused' })).toBe(
      'SEC: could not be read yet (it refuses this server).',
    )
  })

  it('says since when a source is not read, and why', () => {
    const read_at = '2026-12-21T11:05:00Z'
    expect(note({ trouble: 'not_reading', read_at, error: 'unreachable' })).toMatch(
      /^SEC: not read since \d\d:05 \(it does not answer\)\.$/,
    )
    expect(note({ trouble: 'not_reading', read_at, error: 'changed' })).toContain(
      '(its feed has changed)',
    )
    expect(note({ trouble: 'not_reading', read_at })).toMatch(/^SEC: not read since \d\d:05\.$/)
    expect(note({ trouble: 'not_reading', read_at: '2026-12-24T11:05:00Z' })).toBe(
      'SEC: not being read; its last read is dated in the future.',
    )
  })

  it('says since when a source has had nothing new', () => {
    expect(note({ trouble: 'silent', newest_at: '2026-12-18T09:12:00Z' })).toMatch(
      /^SEC: nothing new since 18 Dec \d\d:12\.$/,
    )
    expect(note({ trouble: 'silent', newest_at: null })).toBe(
      'SEC: read, but it has given no headline.',
    )
  })
})

describe('listedAs', () => {
  it('calls only a live entry received', () => {
    expect(listedAs(newsHeadlines.live)).toBe('Received')
    expect(listedAs(newsHeadlines.edited)).toBe('Received')
    expect(listedAs(newsHeadlines.notLive)).toBe('Published')
    expect(listedAs(newsHeadlines.noTime)).toBe('First read')
  })
})

describe('dayHeading', () => {
  it('names today and dates the other days', () => {
    expect(dayHeading(AS_OF, now)).toBe('Today')
    expect(dayHeading('2026-12-18T12:00:00Z', now)).toBe('Fri 18 Dec')
    expect(dayHeading('2025-12-18T12:00:00Z', now)).toBe('Thu 18 Dec 2025')
  })
})
