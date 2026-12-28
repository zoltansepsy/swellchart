import { describe, expect, it } from 'vitest'

import { mulberry32 } from '@/test/candles'

import {
  EDGE,
  GAP,
  SMALL_HEIGHT,
  SMALL_WIDTH,
  TIGHT_HEIGHT,
  columnWidth,
  createColumn,
  crosses,
  layoutColumn,
  layoutSpots,
  MOST_SPOTS,
  leaderPath,
  lineEnd,
  prepareLevels,
  type Column,
  type ColumnView,
  type LevelRow,
  type Segment,
} from './layout'
import type { Box, LevelKind, LevelLabel, SpotLabel } from './types'

const measure = (text: string) => text.length * 7.2
const format = (price: number) => price.toFixed(2)

const level = (id: string, price: number, extra: Partial<LevelLabel> = {}): LevelLabel => ({
  id,
  kind: 'own',
  price,
  text: id,
  short: id,
  tone: 'target',
  rank: 8,
  ...extra,
})

/** A pane in which price 0 is at the bottom and `high` at the top. */
function view(width: number, height: number, high = 100, extra: Partial<ColumnView> = {}) {
  return {
    width,
    height,
    current: high / 2,
    toY: (price: number) => height * (1 - price / high),
    measure,
    reserved: [],
    ...extra,
  } satisfies ColumnView
}

function column(levels: readonly LevelLabel[], v: ColumnView) {
  const rows = prepareLevels(levels, format)
  return { rows, out: layoutColumn(rows, v, createColumn(rows.length)) }
}

const placed = (out: Column, rows: readonly LevelRow[]) =>
  out.slots.slice(0, out.length).map((slot) => ({ ...slot, label: rows[slot.row]!.members[0]! }))

const ids = (out: Column, rows: readonly LevelRow[]) => placed(out, rows).map((s) => s.label.id)

const closer = (a: Box, b: Box) =>
  a.x < b.x + b.w + GAP - 1e-6 &&
  b.x < a.x + a.w + GAP - 1e-6 &&
  a.y < b.y + b.h + GAP - 1e-6 &&
  b.y < a.y + a.h + GAP - 1e-6

describe('level column', () => {
  it('leaves labels at their height, right of everything, when nothing is in the way', () => {
    const { rows, out } = column([level('a', 75), level('b', 25)], view(800, 400))
    const [a, b] = placed(out, rows)
    expect([a!.y + a!.h / 2, b!.y + b!.h / 2]).toEqual([100, 300])
    expect(a!.x + a!.w).toBe(796)
    expect(a!.leader).toBe(false)
  })

  it('pushes neighbours apart around their mean, in price order, 3 px apart', () => {
    const { rows, out } = column([level('low', 49), level('high', 51)], view(800, 400))
    const [high, low] = placed(out, rows)
    expect([high!.label.id, low!.label.id]).toEqual(['high', 'low'])
    expect(low!.y - (high!.y + high!.h)).toBe(GAP)
    expect((high!.y + low!.y + low!.h) / 2).toBeCloseTo(200)
  })

  it('keeps a group at the edge inside the pane', () => {
    const { rows, out } = column(
      [level('a', 100), level('b', 99.5), level('c', 99)],
      view(800, 400),
    )
    expect(placed(out, rows)[0]!.y).toBe(2)
  })

  it('leads a moved label with a line that turns left of every label it passes', () => {
    const long = level('b', 50.1, { text: 'A much longer name than the others' })
    const { rows, out } = column([level('a', 50.2), long, level('c', 50)], view(800, 400))
    const slots = placed(out, rows)
    const last = slots[2]!
    expect(last.leader).toBe(true)
    expect(last.passes).toBe(slots[1]!.x)
    expect(lineEnd(last, 800)).toBe(slots[1]!.x - 12)
    const path = leaderPath(last, 800)
    for (let p = 1; p < path.length; p++)
      for (const other of slots)
        expect(crosses({ from: path[p - 1]!, to: path[p]! }, other)).toBe(false)
  })

  it('stacks own levels outside the pane at the edge, with an arrow', () => {
    const { rows, out } = column([level('up', 500), level('down', -500)], view(800, 400))
    expect(placed(out, rows).map((s) => [s.text, s.off])).toEqual([
      ['up ↑', 1],
      ['down ↓', -1],
    ])
    expect(leaderPath(out.slots[0]!, 800)).toEqual([])
  })

  it('shows count and plan levels outside the pane only near the price, other kinds never', () => {
    const at = (id: string, price: number, kind: LevelKind) => level(id, price, { kind })
    const v = view(800, 400, 100, { current: 90, toY: (p) => (100 - p) * 100 })
    const { rows, out } = column(
      [at('near', 70, 'count'), at('far', 40, 'plan'), at('road', 80, 'roadmap')],
      v,
    )
    expect(ids(out, rows)).toEqual(['near'])
    expect(out.dropped).toBe(0)
  })

  it('drops by rank from the end when there is no room, and counts it', () => {
    const levels = Array.from({ length: 8 }, (_, i) =>
      level(`r${i}`, 50 + i / 10, { rank: i, kind: 'count' }),
    )
    const { rows, out } = column(levels, view(800, 120))
    expect(ids(out, rows).sort()).toEqual(['r0', 'r1', 'r2', 'r3', 'r4'])
    expect(out.dropped).toBe(3)
  })

  it('never drops a label to keep, and shrinks them to 16 px when they need it', () => {
    const levels = Array.from({ length: 6 }, (_, i) =>
      level(`k${i}`, 50 + i / 10, { rank: i + 1, keep: true }),
    )
    const { rows, out } = column([...levels, level('other', 20, { rank: 0 })], view(800, 120))
    expect(out.length).toBe(6)
    expect(placed(out, rows).every((s) => s.h === TIGHT_HEIGHT)).toBe(true)
    expect(out.dropped).toBe(1)
  })

  it('gives up the take profits first with two positions on a very low pane', () => {
    const two = ['long', 'short'].flatMap((side, n) => [
      level(`${side} liquidation`, 10 + n, { rank: 1, keep: true }),
      level(`${side} stop`, 20 + n, { rank: 2, keep: true }),
      level(`${side} entry`, 30 + n, { rank: 3, keep: true }),
      level(`${side} take profit`, 40 + n, { rank: 8, keep: true }),
    ])
    const { rows, out } = column(two, view(800, 120))
    const left = ids(out, rows)
    expect(left).toHaveLength(6)
    expect(left.filter((id) => /stop|liquidation/.test(id))).toHaveLength(4)
    expect(left.filter((id) => id.includes('take profit'))).toEqual([])
    expect(out.dropped).toBe(2)
  })

  it('gives levels of one formatted price one label with both names', () => {
    const { rows, out } = column(
      [
        level('t1', 50.001, { text: 'Target 1', short: 'T1', rank: 9, kind: 'count' }),
        level('tp', 50.002, { text: 'Your take profit', short: 'Take profit', rank: 8 }),
      ],
      view(800, 400),
    )
    expect(placed(out, rows).map((s) => [s.label.id, s.text])).toEqual([
      ['tp', 'Your take profit and target 1'],
    ])
  })

  it('counts orders of one name within a label height', () => {
    const tp = (id: string, price: number, keep = false) =>
      level(id, price, { text: 'Your take profit', short: 'Take profit', keep, fold: true })
    const { rows, out } = column([tp('a', 52), tp('b', 50, true)], view(800, 400))
    expect(placed(out, rows).map((s) => [s.text, s.count])).toEqual([
      ['Your take profit, 2 orders', 2],
    ])
    expect(out.keeps[0]).toBe(1)
  })

  it('uses the short text on a pane below 480 px, or when the long one does not fit', () => {
    const entry = level('e', 50, { text: 'Your entry, long 0.12 BTC', short: 'Your entry' })
    expect(column([entry], view(800, 400)).out.slots[0]!.text).toBe('Your entry, long 0.12 BTC')
    expect(column([entry], view(479, 400)).out.slots[0]!.text).toBe('Your entry')
    const long = level('l', 50, { text: 'x'.repeat(90), short: 'x'.repeat(60) })
    const { out } = column([long], view(320, 400))
    expect(out.slots[0]!.text.endsWith('…')).toBe(true)
    expect(out.slots[0]!.x).toBeGreaterThanOrEqual(16)
  })

  it('takes the long text back when the pane widens again', () => {
    const rows = prepareLevels([level('e', 50, { text: 'x'.repeat(70), short: 'x' })], format)
    const out = createColumn(1)
    expect(layoutColumn(rows, view(500, 400), out).slots[0]!.text).toBe('x')
    expect(layoutColumn(rows, view(1200, 400), out).slots[0]!.text).toHaveLength(70)
  })

  it('keeps clear of reserved boxes that reach into the column', () => {
    const reading = { x: 0, y: 0, w: 800, h: 18 }
    const logo = { x: 10, y: 370, w: 35, h: 19 }
    const { rows, out } = column(
      [level('a', 100), level('b', 0)],
      view(800, 400, 100, { reserved: [reading, logo] }),
    )
    const [a, b] = placed(out, rows)
    expect(a!.y).toBe(18 + GAP)
    expect(b!.y + b!.h).toBe(398)
  })

  it('has the width of its widest label, placed or not', () => {
    const rows = prepareLevels([level('abc', 1000)], format)
    expect(columnWidth(rows, 800, measure)).toBe(Math.ceil(measure('abc ↑')) + 14)
  })

  it('never merges or folds the levels of two positions', () => {
    const own = (group: string, name: string, price: number, rank: number) =>
      level(`${group} ${name}`, price, { text: name, short: name, rank, group, fold: true })
    for (const [name, rank] of [
      ['Stop', 2],
      ['Liquidation', 1],
      ['Entry', 3],
      ['Take profit', 8],
    ] as const) {
      // Close, and at one formatted price.
      for (const price of [52, 50]) {
        const two = [own('long', name, 50, rank), own('short', name, price, rank)]
        const { rows, out } = column(two, view(800, 400))
        expect(placed(out, rows).map((s) => s.count)).toEqual([1, 1])
        expect(rows.map((r) => r.members.length)).toEqual([1, 1])
      }
    }
  })

  it('folds into "N orders" only when asked, and never an entry, stop or liquidation', () => {
    const two = (extra: Partial<LevelLabel>) =>
      column(
        [level('a', 50, { text: 'Same', ...extra }), level('b', 51, { text: 'Same', ...extra })],
        view(800, 400),
      ).out.length
    expect(two({})).toBe(2)
    expect(two({ fold: true, rank: 8 })).toBe(1)
    for (const rank of [1, 2, 3]) expect(two({ fold: true, rank })).toBe(2)
  })

  it('lets a level of no position share the label of one at the same price', () => {
    const { rows, out } = column(
      [
        level('s', 50, { text: 'Short stop', group: 'short', rank: 2 }),
        level('l', 50, { text: 'Long stop', group: 'long', rank: 2 }),
        level('n', 50, { text: 'Price now', rank: 7 }),
      ],
      view(800, 400),
    )
    expect(placed(out, rows).map((s) => s.text)).toEqual(['Long stop and price now', 'Short stop'])
  })

  it('measures a folded label with its count, so it stays in its room', () => {
    const tp = (id: string, price: number) =>
      level(id, price, { text: 'Your take profit', short: 'Take profit', fold: true })
    const levels = [tp('a', 50), tp('b', 50.5), tp('c', 51)]
    for (const width of [390, 800]) {
      const { rows, out } = column(levels, view(width, 400))
      expect(out.slots[0]!.count).toBe(3)
      expect(out.slots[0]!.w).toBeLessThanOrEqual(columnWidth(rows, width, measure))
    }
  })

  it('keeps the arrow on a cut name', () => {
    const far = level('l', 300, { text: 'x'.repeat(90), short: 'x'.repeat(60), keep: true })
    const { out } = column([far], view(320, 400))
    expect(out.slots[0]!.text.endsWith('… ↑')).toBe(true)
  })

  it('gives own levels the room of a reserved box when they need it, but never the logo', () => {
    const keeps = [1, 2, 3].map((i) => level(`k${i}`, 40 + i * 10, { keep: true }))
    const reading = { x: 0, y: 0, w: 800, h: 40 }
    const enough = column(keeps, view(800, 400, 100, { reserved: [reading] }))
    expect(enough.out.top).toBe(43)
    const low = column(keeps, view(800, 90, 100, { reserved: [reading] }))
    expect(low.out.top).toBe(2)
    expect(low.out.length).toBe(3)
    expect(low.out.dropped).toBe(0)
    const logo = { x: 0, y: 70, w: 800, h: 19 }
    expect(column(keeps, view(800, 90, 100, { logo, reserved: [] })).out.bottom).toBe(67)
  })

  it('counts a level to keep without a height as lost', () => {
    const levels = [level('nan', 50, { keep: true }), level('null', 60)]
    const { out } = column(levels, view(800, 400, 100, { toY: (p) => (p === 50 ? NaN : null) }))
    expect([out.length, out.dropped]).toEqual([0, 1])
  })

  it('does not flip between two states while a level moves around a threshold', () => {
    const held = new Map<string, number>()
    const fold = (id: string, price: number) => level(id, price, { text: 'TP', fold: true })
    const out = createColumn(2)
    // 100 px high and 100 in price: one price is one pixel; labels are 20 px high.
    const at = (price: number) =>
      layoutColumn(
        prepareLevels([fold('a', 50), fold('b', price)], format),
        view(800, 100, 100, { held }),
        out,
      ).length
    expect([at(75), at(69), at(71), at(69), at(75), at(71)]).toEqual([2, 1, 1, 1, 2, 2])

    const arrow = (price: number) =>
      layoutColumn(
        prepareLevels([level('k', price, { keep: true })], format),
        view(800, 100, 100, { held }),
        out,
      ).slots[0]!.off
    expect([arrow(99), arrow(101), arrow(99), arrow(95), arrow(99)]).toEqual([0, 1, 1, 0, 0])

    const count = (price: number) =>
      layoutColumn(
        prepareLevels([level('far', price, { kind: 'gap' })], format),
        view(800, 100, 100, { held }),
        out,
      ).length
    expect([count(102), count(99), count(102), count(106), count(102)]).toEqual([0, 1, 1, 0, 0])
  })

  it('drops the same label of two equal ones, whichever way the prices lie', () => {
    const left = (a: number, b: number) => {
      const { rows, out } = column([level('a', a), level('b', b)], view(800, 30))
      return ids(out, rows)
    }
    expect(left(40, 60)).toEqual(['a'])
    expect(left(60, 40)).toEqual(['a'])
  })

  it('leaves out levels without a finite price or a height', () => {
    expect(prepareLevels([level('nan', NaN)], format)).toEqual([])
    expect(column([level('a', 1)], view(800, 400, 100, { toY: () => null })).out.length).toBe(0)
  })
})

describe('a small phone pane', () => {
  const book = [
    level('long liquidation', 10, { rank: 1, keep: true, stays: true }),
    level('long stop', 30, { rank: 2, keep: true, stays: true }),
    // The farthest of them: an entry stays all the same.
    level('long entry', 99, { rank: 3, keep: true, stays: true }),
    level('short entry', 52, { rank: 3, keep: true, warn: 'no stop' }),
    level('long take profit', 80, { rank: 3.5, keep: true }),
    level('short liquidation', 95, { rank: 1, keep: true, stays: true }),
    level('price', 50, { kind: 'price', rank: 4, keep: true }),
    level('invalid', 20, { kind: 'count', rank: 5 }),
    level('target', 60, { kind: 'count', rank: 9 }),
  ]

  it('folds the farthest levels first, and keeps own entries, stops, liquidations and warnings', () => {
    const { rows, out } = column(book, view(300, 200))
    expect(ids(out, rows).sort()).toEqual(
      [
        'long liquidation',
        'long stop',
        'price',
        'short entry',
        'short liquidation',
        'long entry',
      ].sort(),
    )
    expect(out.dropped).toBe(3)
  })

  it('leaves a larger pane as it is', () => {
    const { out } = column(book, view(300, 300))
    expect(out.length).toBe(book.length)
  })
})

describe('narrow panes', () => {
  const NAMES = [
    ['Long stop', 'Long stop'],
    ['≈ Plan stop', '≈ Plan stop'],
    ['Invalid below', 'Invalid below'],
    ['Your entry, long 0.12 BTC', 'Your entry'],
    ['Road map cancelled above', 'Cancelled above'],
    ['Your take profit', 'Take profit'],
  ] as const

  it('keeps every label in its room, off the newest candle and within 45% of the pane', () => {
    const wrong: string[] = []
    for (let seed = 1; seed <= 1000; seed++) {
      const rand = mulberry32(seed)
      const int = (n: number) => Math.floor(rand() * n)
      const width = 300 + int(101)
      const height = 60 + int(600)
      const levels = Array.from({ length: 1 + int(14) }, (_, i) => {
        const [text, short] = NAMES[int(NAMES.length)]!
        return level(`l${i}`, [50, 52, -20, 130][int(4)]! + (int(3) ? 0 : rand()), {
          kind: (['own', 'plan', 'count'] as const)[int(3)],
          text,
          short,
          rank: 1 + int(10),
          keep: rand() < 0.3,
          group: rand() < 0.3 ? 'long' : undefined,
          fold: rand() < 0.5,
        })
      })
      const rows = prepareLevels(levels, format)
      const size = columnWidth(rows, width, measure)
      const out = layoutColumn(rows, view(width, height), createColumn(rows.length))
      const fail = (what: string) => wrong.push(`seed ${seed}: ${what}`)
      if (size > width * 0.45) fail(`column ${size} of ${width}`)
      for (const slot of out.slots.slice(0, out.length)) {
        if (slot.w > size) fail(`${slot.text}: ${slot.w} in a room of ${size}`)
        // At rest the newest candle ends left of the room: the column and `EDGE` on both sides.
        if (slot.x < width - size - 2 * EDGE) fail(`${slot.text} over the newest candle`)
      }
    }
    expect(wrong.slice(0, 5)).toEqual([])
  })

  it('names one by one only what fits, with or without an arrow', () => {
    const at = (price: number) => [
      level('s', price, { text: 'Long stop', short: 'Long stop', kind: 'own', rank: 2 }),
      level('p', price, { text: '≈ Plan stop', short: '≈ Plan stop', kind: 'plan', rank: 4 }),
      level('i', price, { text: 'Invalid below', short: 'Invalid below', kind: 'count', rank: 6 }),
    ]
    for (const [price, text] of [
      [50, 'Long stop +2'],
      [130, 'Long stop +2 ↑'],
    ] as const) {
      const { out } = column(
        at(price).map((l) => ({ ...l, keep: true })),
        view(320, 400),
      )
      expect(out.slots[0]!.text).toBe(text)
    }
  })

  it("puts the name of one's own level first", () => {
    const { rows, out } = column(
      [
        level('i', 50, { text: 'Invalid below', short: 'Invalid', kind: 'count', rank: 6 }),
        level('t', 50, { text: 'Your take profit', short: 'Take profit', rank: 8 }),
      ],
      view(800, 400),
    )
    expect(placed(out, rows)[0]).toMatchObject({ text: 'Your take profit and invalid below' })
    expect([rows[0]!.members[0]!.id, rows[0]!.rank]).toEqual(['t', 6])
  })
})

describe('no swapping on ticks', () => {
  /** The ids placed at each current price, with what the layout remembers kept. */
  function ticks(
    levels: readonly LevelLabel[],
    height: number,
    currents: readonly number[],
    high = 100,
  ) {
    const held = new Map<string, number>()
    const rows = prepareLevels(levels, format)
    const out = createColumn(rows.length)
    return currents.map((current) =>
      ids(layoutColumn(rows, view(800, height, high, { held, current }), out), rows).join(),
    )
  }

  it('keeps the same stop of two while the price crosses their middle', () => {
    const stop = (id: string, price: number) => level(id, price, { rank: 2, keep: true })
    expect(ticks([stop('long', 40), stop('short', 60)], 30, [49, 51, 49, 51])).toEqual(
      Array(4).fill('long'),
    )
  })

  it('lets another level take the place only when it is clearly nearer', () => {
    const tp = (id: string, price: number) => level(id, price)
    // One price is one pixel, and there is 8 px of slack.
    const shownAt = ticks([tp('low', 5), tp('high', 25)], 30, [14, 17, 14, 25, 16], 30)
    expect(shownAt).toEqual(['low', 'low', 'low', 'high', 'high'])
  })

  it('does not flip a target at the 35% limit', () => {
    const target = level('t', 135, { kind: 'count' })
    // 35% of 100 is 35: in at 100, then a little further and back, and at last clearly further.
    expect(ticks([target], 400, [99.8, 100.2, 99.8, 100.2, 98, 99.8])).toEqual([
      '',
      't',
      't',
      't',
      '',
      '',
    ])
  })
})

describe('spot labels', () => {
  const spot = (id: string, x: number, y: number, extra: Partial<SpotLabel> = {}): SpotLabel => ({
    id,
    text: id,
    tone: 'muted',
    rank: 10,
    places: () => [{ x, y }],
    ...extra,
  })
  const spots = (list: SpotLabel[], taken: Box[] = [], leaders: Segment[] = []) =>
    layoutSpots(list, { width: 400, height: 200, measure, taken, leaders })

  it('places by rank and takes the next place when one is taken', () => {
    const second = spot('second', 50, 50, {
      rank: 11,
      places: () => [
        { x: 50, y: 50 },
        { x: 50, y: 90 },
      ],
    })
    const out = spots([second, spot('first', 50, 50)])
    expect(out.placed.map((p) => [p.label.id, p.y])).toEqual([
      ['first', 50],
      ['second', 90],
    ])
  })

  it('takes no place outside the pane or within 3 px of a box, then counts the drop', () => {
    const out = spots(
      [spot('out', 390, 50), spot('near', 100, 72)],
      [{ x: 90, y: 50, w: 60, h: 20 }],
    )
    expect(out.placed).toEqual([])
    expect(out.dropped).toBe(2)
    expect(spots([spot('clear', 100, 73)], [{ x: 90, y: 50, w: 60, h: 20 }]).dropped).toBe(0)
  })

  it('tries the short text before it drops a label', () => {
    const out = spots([spot('long', 340, 50, { text: 'a very long name', short: 'short' })])
    expect(out.placed.map((p) => p.text)).toEqual(['short'])
  })

  it('merges one key at one spot, with the text the caller makes', () => {
    const merge = (l: readonly SpotLabel[]) => ({ text: `${l.length} news` })
    const news = (id: string, x: number) => spot(id, x, 100, { mergeKey: 'news', merge })
    const out = spots([news('a', 100), news('b', 112), news('c', 300)])
    expect(out.placed.map((p) => p.text)).toEqual(['2 news', 'c'])
    expect(
      spots([spot('x', 9, 9, { mergeKey: 'k' }), spot('y', 9, 9, { mergeKey: 'k' })]).placed,
    ).toMatchObject([{ text: 'x and y' }])
  })

  it('draws a leader only from another place, and never through a name', () => {
    const target = () => ({ x: 20, y: 100 })
    const moved = spot('moved', 0, 0, {
      leader: target,
      places: () => [
        { x: 0, y: 0 },
        { x: 100, y: 90 },
        { x: 20, y: 130 },
      ],
    })
    const out = spots([moved], [{ x: 50, y: 85, w: 30, h: 30 }])
    expect(out.placed[0]).toMatchObject({ y: 130, leader: { from: target() } })
    expect(spots([spot('home', 100, 100, { leader: target })]).placed[0]!.leader).toBeNull()
  })

  it('keeps names off candles: the short text next, then dropped and counted', () => {
    const candle = { x: 100, w: 10 }
    const asked: boolean[] = []
    const covers = (box: Box, bodyOnly: boolean) => {
      asked.push(bodyOnly)
      return box.x < candle.x + candle.w && box.x + box.w > candle.x
    }
    const on = (list: SpotLabel[]) =>
      layoutSpots(list, { width: 400, height: 200, measure, taken: [], leaders: [], covers })
    const long = on([spot('a', 60, 50, { text: 'a long name', short: 'a' })])
    expect(long.placed.map((p) => p.text)).toEqual(['a'])
    const none = on([spot('b', 100, 50), spot('pill', 100, 90, { look: 'pill' })])
    expect([none.dropped, none.lost.map((l) => l.id)]).toEqual([2, ['b', 'pill']])
    expect(asked).toEqual([false, false, false, true])
  })

  it('counts the labels that come after folded levels, and places the others', () => {
    const view = { width: 400, height: 200, measure, taken: [], leaders: [], levelsFolded: true }
    const out = layoutSpots([spot('move', 50, 50, { afterLevels: true }), spot('b', 50, 90)], view)
    expect(out.placed.map((p) => p.label.id)).toEqual(['b'])
    expect([out.dropped, out.lost.map((l) => l.id)]).toEqual([1, ['move']])
  })

  it('keeps labels off leader lines', () => {
    const line = { from: { x: 0, y: 55 }, to: { x: 200, y: 55 } }
    expect(spots([spot('on', 50, 50)], [], [line]).dropped).toBe(1)
  })
})

describe('1,000 random panes', () => {
  const NAMES = ['Your entry', 'Your stop', 'Take profit', 'Liquidation', 'Target 1', 'Invalid']
  const KINDS: LevelKind[] = ['own', 'plan', 'count', 'price', 'roadmap', 'gap']

  function random(seed: number) {
    const rand = mulberry32(seed)
    const int = (n: number) => Math.floor(rand() * n)
    const width = 320 - 62 + int(1700)
    const height = 120 + int(rand() < 0.5 ? 100 : 800)
    const levels = Array.from({ length: int(30) }, (_, i) => {
      const name = NAMES[int(NAMES.length)]!
      return level(`l${i}`, int(3) === 0 ? 50 + int(3) : rand() * 160 - 30, {
        kind: KINDS[int(KINDS.length)]!,
        text: rand() < 0.3 ? `${name}, long 0.12 BTC and more` : name,
        short: name,
        rank: 1 + int(16),
        keep: rand() < 0.2,
        group: rand() < 0.3 ? (rand() < 0.5 ? 'long' : 'short') : undefined,
        fold: rand() < 0.3,
      })
    })
    const reserved: Box[] = []
    if (rand() < 0.3) reserved.push({ x: 0, y: 0, w: 100 + int(300), h: 18 })
    const logo = rand() < 0.3 ? { x: 10, y: height - 29, w: 35, h: 19 } : null
    const list = Array.from({ length: int(30) }, (_, i): SpotLabel => {
      const x = rand() * width
      const y = rand() * height
      return {
        id: `s${i}`,
        text: `name ${'x'.repeat(int(20))}`,
        short: rand() < 0.5 ? 'n' : undefined,
        tone: 'muted',
        look: rand() < 0.3 ? 'pill' : 'plate',
        rank: 10 + int(7),
        mergeKey: rand() < 0.2 ? `k${int(3)}` : undefined,
        leader: rand() < 0.5 ? () => ({ x, y }) : undefined,
        places: (w, h) => [
          { x: x - w / 2, y: y - h - 6 },
          { x: x - w / 2, y: y + 6 },
          { x: x + 8, y: y - h / 2 },
          { x: x - w - 26, y: y + 30 },
        ],
      }
    })
    return { width, height, levels, reserved, logo, spots: list }
  }

  function run(seed: number) {
    const { width, height, levels, reserved, logo, spots } = random(seed)
    const { rows, out } = column(levels, view(width, height, 100, { reserved, logo }))
    const slots = placed(out, rows)
    const leaders: Segment[] = []
    for (const slot of slots) {
      const path = leaderPath(slot, width)
      for (let p = 1; p < path.length; p++) leaders.push({ from: path[p - 1]!, to: path[p]! })
    }
    const free = layoutSpots(spots, {
      width,
      height,
      measure,
      taken: [...reserved, ...(logo ? [logo] : []), ...slots],
      leaders,
    })
    const all = [...leaders, ...free.placed.flatMap((p) => (p.leader ? [p.leader] : []))]
    return { width, height, rows, out, slots, reserved, logo, spots: free, leaders: all }
  }

  it('never breaks a rule of the layout', () => {
    const wrong: string[] = []
    for (let seed = 1; seed <= 1000; seed++) {
      const { width, height, rows, out, slots, reserved, logo, spots, leaders } = run(seed)
      const fail = (what: string) => wrong.push(`seed ${seed}: ${what}`)
      const boxes: Box[] = [...slots, ...spots.placed]
      boxes.forEach((a, i) => {
        if (a.x < 0 || a.y < 0 || a.x + a.w > width || a.y + a.h > height + 1e-6)
          fail('a box outside the pane')
        for (const b of boxes.slice(i + 1)) if (closer(a, b)) fail('too close')
        if (logo && closer(a, logo)) fail('on the logo')
        for (const line of leaders) if (crosses(line, a)) fail('a leader through a label')
      })
      for (const box of reserved) {
        if (spots.placed.some((p) => closer(p, box))) fail('a spot on a reserved box')
        // Only the levels that must stay may take a reserved box's room.
        if (slots.some((s) => closer(s, box)) && slots.some((s) => !out.keeps[slots.indexOf(s)]))
          fail('a reserved box covered')
      }
      for (let i = 1; i < slots.length; i++)
        if (rows[slots[i]!.row]!.price > rows[slots[i - 1]!.row]!.price) fail('out of order')

      // A label to keep is there whenever the labels to keep fit at all.
      const shownIds = new Set(slots.map((s) => s.row))
      // On a small pane only some of them stay (see "a small phone pane").
      const small = width < SMALL_WIDTH && height < SMALL_HEIGHT
      const toKeep = rows.filter((r) =>
        small
          ? r.keep && r.members.some((m) => m.stays || m.kind === 'price' || m.warn !== undefined)
          : r.keep,
      )
      const room = Math.floor((out.bottom - out.top + GAP) / (TIGHT_HEIGHT + GAP))
      if (toKeep.length <= room) {
        const stoodFor = slots.reduce((n, s) => n + s.count - 1, 0)
        const missing = toKeep.filter((r) => !shownIds.has(rows.indexOf(r))).length
        if (missing > stoodFor) fail('a label to keep is missing')
      }
    }
    expect(wrong.slice(0, 5)).toEqual([])
  })

  it('gives the same output for the same input, in any order of asking', () => {
    const simple = (seed: number) => {
      const { slots, spots } = run(seed)
      return JSON.stringify([slots.map((s) => ({ ...s, row: 0, label: s.label.id })), spots.placed])
    }
    for (let seed = 1; seed <= 100; seed++) expect(simple(seed)).toBe(simple(seed))
    const { levels, width, height } = random(5)
    const straight = column(levels, view(width, height))
    const turned = column([...levels].reverse(), view(width, height))
    expect(placed(turned.out, turned.rows)).toEqual(placed(straight.out, straight.rows))
  })
})

describe('many spots in view', () => {
  it('tries the best ranked and counts the rest', () => {
    const spots = Array.from({ length: MOST_SPOTS + 5 }, (_, i) => ({
      id: `s${i}`,
      text: 'x',
      tone: 'muted' as const,
      rank: i,
      places: () => [{ x: 10 + (i % 10) * 40, y: 10 + Math.floor(i / 10) * 30 }],
    }))
    const out = layoutSpots(spots, {
      width: 800,
      height: 600,
      measure: () => 8,
      taken: [],
      leaders: [],
    })
    expect(out.placed).toHaveLength(MOST_SPOTS)
    expect(out.lost.map((l) => l.id)).toEqual(['s60', 's61', 's62', 's63', 's64'])
  })
})
