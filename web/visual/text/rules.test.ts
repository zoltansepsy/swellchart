import { describe, expect, it } from 'vitest'

import {
  compare,
  entries,
  findings,
  serialize,
  update,
  type Box,
  type Known,
  type PageText,
} from './rules.ts'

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
    layer: null,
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

  it('ignores text scrolled away and the lines of one text', () => {
    expect(rules(entry, text('Stop', [0, 0, 50, 10], { visible: null }))).toEqual([])
    expect(rules(entry, text('Stop', [0, 0, 50, 10], { unit: entry.unit }))).toEqual([])
  })

  it('drops the copy on a second canvas, but not two texts of one canvas or of the page', () => {
    const drawn = (layer: number) => text('Take profit', [0, 0, 50, 10], { canvas: true, layer })
    expect(rules(drawn(1), drawn(2))).toEqual([])
    expect(rules(drawn(1), drawn(1))).toEqual(['R1'])
    expect(rules(drawn(1), drawn(2), drawn(2))).toEqual(['R1'])
    expect(rules(text('Take profit', [0, 0, 50, 10]), text('Take profit', [0, 0, 50, 10]))).toEqual(
      ['R1'],
    )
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
  const alone = (words: string, y = 20) => text(words, [10, y, 40, y + 10])
  const small = (words: string, y: number) => text(words, [200, y, 240, y + 8], { size: 9 })
  const where = 'story@390'
  const listed = (...items: PageText[]): Known => entries(where, found(...items))
  const check = (now: PageText[], known: Known) => compare(where, found(...now), known)

  it('names texts and pairs without places, and only counts R4', () => {
    const pair = [text('Stop', [200, 0, 240, 10]), text('Entry', [210, 2, 260, 12])]
    expect(listed(alone('16%'), ...pair, small('Liq', 100), small('Loss', 200))).toEqual({
      'story@390 R1: «Entry» × «Stop»': 1,
      'story@390 R3: «16%»': 1,
      'story@390 R4': 2,
    })
  })

  it('passes what it knows, wherever it is now', () => {
    expect(check([alone('16%', 300)], listed(alone('16%'))).problems).toEqual([])
  })

  it('fails when one finding is swapped for another', () => {
    const { problems, fresh } = check([alone('24%')], listed(alone('16%')))
    expect(problems).toEqual([
      'NEW story@390 R3: «24%» (found 1, known 0)',
      '  story@390: "24%" stands alone at (10, 20)',
    ])
    expect(fresh).toHaveLength(1)
  })

  it('fails on one new finding although there are fewer, and names only that one', () => {
    const known = listed(alone('1', 0), alone('2', 100), alone('3', 200))
    const { problems, fresh } = check([alone('1', 0), alone('9', 100)], known)
    expect(problems).toHaveLength(2)
    expect(problems[0]).toContain('NEW story@390 R3: «9»')
    expect(fresh.map((f) => f.what)).toEqual(['«9»'])
  })

  it('counts repeats', () => {
    const known = listed(alone('16%'))
    const { problems, fresh } = check([alone('16%'), alone('16%', 100)], known)
    expect(problems[0]).toBe('NEW story@390 R3: «16%» (found 2, known 1)')
    expect(fresh).toHaveLength(2)
  })

  it('says to update when there is nothing new and something is gone', () => {
    const known = { ...listed(alone('16%')), 'story@390 R4': 2, 'story@390-zoomed-in R4': 1 }
    const { problems, fresh } = check([small('Liq', 100)], known)
    expect(problems[0]).toContain('fewer is good. Run `pnpm visual:text:update`')
    expect(problems.slice(1)).toEqual([
      '  story@390 R3: «16%» (found 0, known 1)',
      '  story@390 R4 (found 1, known 2)',
    ])
    expect(fresh).toEqual([])
  })

  it('is updated with every added entry printed, and totals', () => {
    const old = { 'a@390 R3: «1»': 2, 'a@390 R4': 5, 'b@390 R3: «2»': 1, 'gone@390 R4': 3 }
    const ran = new Map([['a@390', { 'a@390 R3: «7»': 1, 'a@390 R4': 6 }]])
    const { list, report } = update(old, ran, (story) => story !== 'gone')
    expect(list).toEqual({ 'a@390 R3: «7»': 1, 'a@390 R4': 6, 'b@390 R3: «2»': 1 })
    expect(report).toEqual([
      'added 1 × a@390 R3: «7»',
      'added 1 × a@390 R4',
      'text-known.json: 2 findings added, 5 removed',
    ])
  })

  it('is written sorted, one entry a line, with a blank line between stories', () => {
    const file = serialize({ 'b@390 R4': 1, 'a@390 R4': 2, 'a@390 R3: «"x"»': 1 })
    expect(file).toBe('{\n  "a@390 R3: «\\"x\\"»": 1,\n  "a@390 R4": 2,\n\n  "b@390 R4": 1\n}\n')
    expect(JSON.parse(file)).toHaveProperty(['b@390 R4'], 1)
  })
})
