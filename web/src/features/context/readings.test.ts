import { describe, expect, it } from 'vitest'

import {
  chipWords,
  historySentence,
  isMarked,
  readingNotes,
  formatRatio,
} from '@/features/context/readings'
import {
  markedMarketContext,
  newMarketContext,
  quietMarketContext,
  refusedMarketContext,
} from '@/test/marketContextFixtures'

const NOW = new Date('2026-12-21T15:00:00Z')

describe('market readings', () => {
  it('marks every word but normal and calm', () => {
    expect(['crowded_long', 'crowded_short', 'tense'].map((w) => isMarked(w as never))).toEqual([
      true,
      true,
      true,
    ])
    expect(isMarked('normal')).toBe(false)
    expect(isMarked('calm')).toBe(false)
  })

  it('puts the words that are not normal on the chip', () => {
    expect(chipWords(quietMarketContext)).toEqual([])
    expect(chipWords(markedMarketContext).map((w) => w.text)).toEqual(['Crowded long', 'Tense'])
    const calm = {
      ...quietMarketContext,
      volatility: { ...quietMarketContext.volatility, reading: 'calm' as const },
    }
    expect(chipWords(calm)).toEqual([{ text: 'Calm', marked: false }])
  })

  it('says why there is no word', () => {
    const notes = (reading: (typeof quietMarketContext)['volatility']) =>
      readingNotes(reading, 'Deribit', NOW)
    expect(notes(quietMarketContext.volatility)).toEqual([])
    expect(notes(newMarketContext.volatility)).toEqual(['Not read yet.'])
    expect(readingNotes(newMarketContext.crowd, 'Binance', NOW)).toEqual([
      'Not enough history yet.',
    ])
    expect(readingNotes(refusedMarketContext.crowd, 'Binance', NOW, ' Ask.')).toEqual([
      'Binance refuses this server. Ask.',
    ])
    const [old, unread] = notes(refusedMarketContext.volatility)
    expect(old).toMatch(/^Last value .*: not up to date\.$/)
    expect(unread).toBe('Deribit could not be read.')
  })

  it('says nothing of a passing fault while the value is fresh', () => {
    const reading = { ...quietMarketContext.volatility, error: 'unreachable' as const }
    expect(readingNotes(reading, 'Deribit', NOW)).toEqual([])
    expect(readingNotes({ ...reading, value: null, error: 'changed' }, 'Deribit', NOW)).toEqual([
      'Deribit could not be read: its answer has changed.',
    ])
  })

  it('puts the history line in words', () => {
    const points = [
      { ts: '2026-11-21T16:00:00Z', value: 0.92 },
      { ts: '2026-12-21T15:00:00Z', value: 1.61 },
    ]
    expect(historySentence(points, 1.24, formatRatio)).toBe(
      '30 days: from 0.92 to 1.61, average 1.24',
    )
    expect(historySentence(points.slice(1), 1.61, formatRatio)).toMatch(/^1 day:/)
  })
})
