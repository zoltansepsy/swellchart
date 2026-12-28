import { describe, expect, it } from 'vitest'

import { warningRow } from '@/features/chart/bar/notes'

/** A line of 40 characters. */
const fits = (line: string) => line.length <= 40

describe('warningRow', () => {
  it('is not there without a warning or a note', () => {
    expect(warningRow([], [], fits)).toBeNull()
  })

  it('shows the first two whole', () => {
    expect(warningRow(['No new price', 'Crowded short'], [], fits)).toEqual({
      first: 'No new price',
      second: ['Crowded short'],
      more: null,
    })
  })

  it('adds more while they fit, and counts the rest in words', () => {
    expect(warningRow(['A', 'Crowded short', 'Calendar may be out of date'], [], fits)).toEqual({
      first: 'A',
      second: ['Crowded short'],
      more: '1 more warning',
    })
  })

  it('counts notes only when every warning is shown', () => {
    const notes = ['Trend filter: up, size limit 62%', 'Road map: stage 2 of 3']
    expect(warningRow(['A', 'B'], notes, fits)).toEqual({
      first: 'A',
      second: ['B'],
      more: '2 more notes',
    })
  })

  it('never counts a warning among notes', () => {
    const long = 'x'.repeat(50)
    expect(warningRow(['A', long, long], ['note'], fits)).toEqual({
      first: 'A',
      second: [long],
      more: '1 more warning',
    })
  })
})
