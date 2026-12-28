import { describe, expect, it } from 'vitest'

import { phoneWarnings, type WarningsInput } from '@/features/chart/bar/warnings'
import { toChartPositions } from '@/features/account/queries'
import { position } from '@/test/accountFixtures'

const nothing: WarningsInput = {
  price: [],
  positions: [],
  positionsDrawn: true,
  readAt: null,
  outage: null,
  passed: null,
  conflicts: [],
  market: [],
  calendar: null,
  trend: null,
  others: [],
  updatesPaused: false,
  road: null,
  elsewhere: null,
}
const texts = (input: Partial<WarningsInput>) => {
  const { warnings, notes } = phoneWarnings({ ...nothing, ...input })
  return { warnings: warnings.map((w) => w.text), notes: notes.map((n) => n.text) }
}

describe('the warnings of the phone chart', () => {
  it('put the price first, the own position second and other markets last', () => {
    const [bare] = toChartPositions({ positions: [position({ exits: [] })] })
    expect(
      texts({
        price: [{ text: 'No new price', detail: '' }],
        positions: [bare!],
        calendar: 'CPI in 3 h',
        others: [{ text: 'CME: no new price', detail: '' }],
      }).warnings,
    ).toEqual(['No new price', 'No stop on your position', 'CPI in 3 h', 'CME: no new price'])
  })

  it('count the paused updates among the warnings, and mark an old trend limit', () => {
    expect(
      texts({
        updatesPaused: true,
        trend: { flat: true, limit: '0%', oldSince: '20 Dec' },
      }),
    ).toEqual({
      warnings: ['Live updates are paused', 'Trend filter as of 20 Dec'],
      notes: ['Trend filter: flat, stand aside on the long side (old)'],
    })
  })
})

describe('the words of the warnings', () => {
  it('name the market mood and the replay disagreement', () => {
    const { warnings } = phoneWarnings({
      ...nothing,
      market: ['Crowded long', 'Tense'],
      replayDisagrees: { with: ['4h'], detail: 'x' },
    })
    expect(warnings.map((w) => w.text)).toEqual([
      'Disagrees with 4h',
      'Market mood: crowded long',
      'Market mood: tense',
    ])
    expect(warnings[1]!.detail).toContain('The Market mood card has the figures.')
  })
})
