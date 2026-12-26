import { describe, expect, it } from 'vitest'

import { compare, findings, type Box, type PageText } from './rules.ts'

let unit = 0
function text(words: string, box: Box, over: Partial<PageText> = {}): PageText {
  return {
    text: words,
    unit: unit++,
    box,
    line: box,
    visible: box,
    size: 12,
    cut: false,
    canvas: false,
    axis: false,
    wave: false,
    labelled: false,
    ...over,
  }
}
const found = (...items: PageText[]) => findings({ items, width: 390, scrollWidth: 390 })
const rules = (...items: PageText[]) => found(...items).map((f) => f.rule)

describe('R1, two texts touch', () => {
  const entry = text('Entry', [0, 0, 50, 10])

  it('counts an overlap of more than 1 px across and 1.5 px down', () => {
    const other = text('Stop', [41, 4, 90, 14])
    expect(found(entry, other)[0]!.message).toBe('"Entry" touches "Stop" by 9×6 px at (41, 4)')
  })

  it('lets boxes that only meet pass', () => {
    expect(rules(entry, text('Stop', [49, 0, 90, 10]))).toEqual([])
    expect(rules(entry, text('Stop', [0, 8.5, 50, 18]))).toEqual([])
  })

  it('ignores text scrolled away, the lines of one text, and a text drawn twice', () => {
    expect(rules(entry, text('Stop', [0, 0, 50, 10], { visible: null }))).toEqual([])
    expect(rules(entry, text('Stop', [0, 0, 50, 10], { unit: entry.unit }))).toEqual([])
    expect(rules(entry, text('Entry', [0.5, 0, 50.5, 10]))).toEqual([])
  })
})

describe('R3, a number stands alone', () => {
  const number = (over: Partial<PageText> = {}) => text('≈ 95,980', [100, 40, 160, 52], over)

  it('finds a number without a name', () => {
    expect(found(number())[0]!.message).toBe('"≈ 95,980" stands alone at (100, 40)')
  })

  it('takes a word beside it or right above it as its name', () => {
    expect(rules(number(), text('spot', [60, 40, 89, 52]))).toEqual([])
    expect(rules(number(), text('Fills at', [100, 22, 150, 34]))).toEqual([])
    expect(rules(number(), text('spot', [40, 40, 80, 52]))).toEqual(['R3'])
    expect(rules(number(), text('Fills at', [105, 22, 150, 34]))).toEqual(['R3'])
    expect(rules(number(), text('at', [70, 40, 90, 52]))).toEqual(['R3'])
  })

  it('takes a table head, an axis and a wave number as named', () => {
    expect(rules(number({ labelled: true }))).toEqual([])
    expect(rules(number({ axis: true, canvas: true }))).toEqual([])
    expect(rules(number({ wave: true, canvas: true }))).toEqual([])
    expect(rules(number({ canvas: true }))).toEqual(['R3'])
  })

  it('leaves a number with a word or unit in it alone', () => {
    expect(rules(text('0.12 BTC', [0, 0, 50, 10]))).toEqual([])
  })
})

it('finds cut text, small text and sideways scrolling', () => {
  expect(rules(text('Cancelled', [0, 0, 50, 10], { cut: true }))).toEqual(['R2'])
  expect(rules(text('Waiting', [0, 0, 50, 10], { size: 11 }))).toEqual(['R4'])
  const page = findings({ items: [], width: 390, scrollWidth: 412 })
  expect(page[0]!.message).toBe('the page scrolls sideways: 412 px in a 390 px window')
})

describe('the known list', () => {
  const alone = found(text('16%', [10, 20, 40, 30]))

  it('passes what it knows', () => {
    expect(compare('story @390', alone, { R3: 1 })).toEqual([])
  })

  it('names the texts when a number rises', () => {
    expect(compare('story @390', alone)).toEqual([
      'story @390: R3 found 1, known 0',
      'story @390: "16%" stands alone at (10, 20)',
    ])
  })

  it('fails when a number falls without the list', () => {
    expect(compare('story @390', [], { R1: 2 })[0]).toContain('R1 found 0, known 2. Fewer is good')
  })
})
