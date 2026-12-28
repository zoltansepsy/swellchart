import { describe, expect, it } from 'vitest'

import {
  cancelText,
  distanceText,
  headingText,
  shortPrice,
  signedPercent,
  stateText,
  timing,
  windowText,
  zoneDistance,
  zoneText,
} from '@/features/roadmap/text'
import { roadMaps } from '@/test/roadMapFixtures'

const [first, , third, fourth] = roadMaps.waiting.stages

describe('road map words', () => {
  it('writes zones, open ends included', () => {
    expect(zoneText(first!)).toBe('31,000–33,000')
    expect(zoneText(third!, shortPrice)).toBe('2.7k–3.3k')
    expect(headingText(fourth!)).toBe('up, above 126,199.63')
    expect(headingText(first!)).toBe('down to 31,000–33,000')
  })

  it.each([
    ['2027-01-01', '2027-03-31', 'Jan–Mar 2027'],
    ['2028-01-01', '2029-12-31', '2028–2029'],
    ['2030-10-01', '2031-03-31', 'Oct 2030–Mar 2031'],
    ['2027-02-01', '2027-02-28', 'Feb 2027'],
    ['2027-02-03', '2027-03-09', '3 Feb 2027–9 Mar 2027'],
    ['2027-02-01', null, 'from Feb 2027'],
    [null, '2027-02-27', 'until 27 Feb 2027'],
    [null, null, null],
  ])('writes the window %s to %s', (from, to, words) => {
    expect(windowText(from, to)).toBe(words)
  })

  it('says how far the zone is from the price', () => {
    expect(zoneDistance(32_000, first!)).toBe(0)
    expect(distanceText(0)).toBe('Price is in the zone')
    expect(distanceText(zoneDistance(49_415, first!))).toBe('33.2% below the price')
    expect(distanceText(zoneDistance(100_000, fourth!))).toBe('26.2% above the price')
    expect(signedPercent(zoneDistance(49_415, first!))).toBe('−33.2%')
    expect(signedPercent(0.821)).toBe('+82.1%')
    expect(signedPercent(0.0001)).toBe('0.0%')
  })

  it('compares the dates with what happened', () => {
    expect(timing(first!, '2026-12-21')).toBeNull()
    expect(timing(first!, '2027-04-01')).toBe('later than planned')
    expect(timing(roadMaps.reached.stages[0]!, '2026-12-21')).toBe('earlier than planned')
  })

  it('names where a cancel level comes from', () => {
    const previous = roadMaps.second.stages[0]!
    expect(cancelText({ price: 64_603.12, own: true }, 'above', undefined)).toBe(
      'Above 64,603.12 (your level)',
    )
    expect(cancelText({ price: 31_000, own: false }, 'below', previous)).toBe(
      "Below 31,000 (stage 1's low)",
    )
    expect(cancelText({ price: 31_500, own: false }, 'below', previous)).toBe(
      "Below 31,500 (stage 1's low as reached)",
    )
  })

  it('says the state of a map', () => {
    expect(stateText(roadMaps.waiting)).toBe('Stage 1 of 4 · waiting for price')
    expect(stateText(roadMaps.reached)).toBe('Stage 1 of 4 · zone reached, not done yet')
    expect(stateText(roadMaps.cancelled)).toBe('Cancelled')
    expect(stateText(roadMaps.done)).toBe('All stages done')
  })
})
