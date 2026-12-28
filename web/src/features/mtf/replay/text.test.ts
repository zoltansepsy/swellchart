import { describe, expect, it } from 'vitest'

import {
  countsText,
  phoneReplayLabel,
  replayAnnouncement,
  replayLabel,
  replayTimeText,
} from '@/features/mtf/replay/text'

const at = (iso: string) => Date.parse(iso) / 1000

describe('replay texts', () => {
  it('give the instant for intraday steps', () => {
    const close = at('2026-12-21T14:00:00Z')
    expect(replayTimeText(close, '1h')).toBe('Mon 21 Dec 2026 14:00 UTC')
    expect(replayLabel(close, '1h')).toBe('Replay: bars up to Mon 21 Dec 2026 14:00 UTC')
    expect(replayAnnouncement(close, '1h')).toBe('Replay at Mon 21 Dec 2026 14:00 UTC.')
    expect(countsText(close, '4h')).toBe('Counts as of Mon 21 Dec 2026 14:00 UTC')
  })
  it('are short on a phone, with the year only when it is another one', () => {
    const close = at('2026-12-18T13:00:00Z')
    const now = new Date('2026-12-21T15:00:00Z')
    expect(phoneReplayLabel(close, '1h', now)).toBe('Replay, up to 18 Dec 13:00 UTC')
    expect(phoneReplayLabel(close, '1d', now)).toBe('Replay, through 17 Dec')
    expect(phoneReplayLabel(close, '1w', now)).toBe('Replay, through week of 7 Dec')
    expect(phoneReplayLabel(close, '1h', new Date('2027-01-02T00:00:00Z'))).toBe(
      'Replay, up to 18 Dec 2026 13:00 UTC',
    )
  })
  it('name the last daily bar included, not the day after it', () => {
    const close = at('2026-12-17T00:00:00Z') // the close of Wednesday the 16th
    expect(replayTimeText(close, '1d')).toBe('through Wed 16 Dec 2026')
    expect(replayLabel(close, '1d')).toBe('Replay: bars through Wed 16 Dec 2026')
    expect(countsText(close, '1d')).toBe('Counts through Wed 16 Dec 2026')
    // A time inside the next day still has the 16th as its last daily bar.
    expect(replayTimeText(close + 3600, '1d')).toBe('through Wed 16 Dec 2026')
  })
  it('name the last weekly bar included by its Monday', () => {
    const close = at('2026-12-21T00:00:00Z') // Monday: the week of the 14th has closed
    expect(replayTimeText(close, '1w')).toBe('through the week of Mon 14 Dec 2026')
    expect(replayTimeText(close - 1, '1w')).toBe('through the week of Mon 7 Dec 2026')
  })
})
