import { describe, expect, it } from 'vitest'

import { oldWords } from './old-words.ts'

const texts = (...all: string[]) => all.map((text) => ({ text }))

describe('old names', () => {
  it('finds them in a text', () => {
    const found = [
      'Scenarios',
      'This scenario',
      'Inv 92,506.51',
      'Inv: none',
      '· T1 101,010.23',
      'T2 and T3',
    ]
    expect(oldWords('news-screen--y', texts(...found))).toEqual(found)
  })

  it('leaves the new names and longer words alone', () => {
    const fine = ['Wave counts', 'Invalid below', 'Invested', 'Target 1', 'BT1C']
    expect(oldWords('news-screen--y', texts(...fine))).toEqual([])
  })

  it('passes over the stories still to be renamed', () => {
    expect(oldWords('chart-dense--all', texts('T1'))).toEqual([])
    expect(oldWords('plans-screen--default', texts('T1'))).toEqual([])
    expect(oldWords('plans-screen--default', texts('Scenarios'))).toEqual(['Scenarios'])
  })

  it('excuses only the word of an entry, not the rest of its text', () => {
    const mixed = 'T1 and T2 of this scenario'
    expect(oldWords('plans-screen--default', texts(mixed))).toEqual([mixed])
    expect(oldWords('chart-dense--all', texts('Inv T3', 'Inv of a scenario'))).toEqual([
      'Inv of a scenario',
    ])
  })
})
