import { describe, expect, it } from 'vitest'

import { NOTE_TEXT, releaseCard, releaseSpots } from '@/features/context/chart/marks'
import type { ReleaseMark } from '@/features/context/chart/releaseMarks'

const mark = (time: number, ...events: ReleaseMark['events']): ReleaseMark => ({
  time,
  events,
  state: 'coming',
})
const where = { x: (time: number) => time, size: () => ({ width: 400, height: 300 }) }

describe('release names', () => {
  it('name each line by what comes out, the more important one first', () => {
    const spots = releaseSpots(
      [mark(100, 'cpi', 'jobs_report'), mark(200, 'fomc_statement')],
      where,
    )
    expect(spots.map((s) => s.text)).toEqual([
      'Inflation (CPI) · Jobs report',
      'Fed decision',
      NOTE_TEXT,
    ])
    expect(spots[1]!.rank).toBeLessThan(spots[0]!.rank)
    expect(spots[0]!.places(40, 18)).toEqual([{ x: 80, y: 259 }])
    expect(spots[2]!.places(40, 18)).toEqual([])
  })

  it('give way to one note when the lines would crowd', () => {
    const spots = releaseSpots(
      Array.from({ length: 4 }, (_, i) => mark(100 + i * 10, 'cpi')),
      where,
    )
    expect(spots[0]!.places(40, 18)).toEqual([])
    expect(spots.at(-1)!.places(200, 18).length).toBeGreaterThan(0)
  })

  it('have a card with the time and whether it is due', () => {
    const marks = [
      { ...mark(Date.parse('2027-01-13T13:30:00Z') / 1000, 'cpi'), state: 'due' as const },
    ]
    const card = releaseCard(
      marks,
      Date.parse('2027-01-13T12:00:00Z'),
      `release:${marks[0]!.time}`,
    )!
    expect(card).toMatchObject({ name: 'Inflation (CPI)', term: 'cpi' })
    expect(card.lines.join()).toContain('moves are larger than usual')
    expect(releaseCard(marks, 0, 'gap:1')).toBeNull()
  })
})

describe('on a phone', () => {
  it('falls back to the short word, never a dot over the candles', () => {
    const marks = [{ time: 1, events: ['cpi' as const], state: 'due' as const }]
    const where = { x: () => 100, size: () => ({ width: 400, height: 300 }) }
    expect(releaseSpots(marks, { ...where, phone: true })[0]).toMatchObject({
      short: 'CPI',
      shortOver: false,
      atNewest: true,
    })
    expect(releaseSpots(marks, where)[0]).toMatchObject({ short: '•', shortOver: true })
  })
})
