import { describe, expect, it } from 'vitest'

import {
  columnBlocks,
  createColumn,
  columnWidth,
  layoutColumn,
  layoutSpots,
  prepareLevels,
  GAP,
} from '@/features/chart/overlays/labels/layout'
import type { Box, LevelKind, LevelLabel, Point } from '@/features/chart/overlays/labels/types'
import { buildDrawing } from '@/features/scenarios/chart/drawing'
import { countSpots } from '@/features/scenarios/chart/spots'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

/** The price pane of a 390 px phone, and the plot's share of it. */
const WIDTH = 320
const HEIGHT = 600
const measure = (text: string) => text.length * 7.2
const base = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '4h' }), tf: '4h' })[0]!

const level = (id: string, kind: LevelKind, price: number, rank: number): LevelLabel => ({
  id,
  kind,
  price,
  rank,
  text: id,
  short: id,
  tone: 'muted',
  keep: kind === 'own',
})

const PRICE = level('Price now', 'price', 160, 4)
const MINE = [
  level('Your entry', 'own', 150, 2),
  level('Your stop', 'own', 128, 1.5),
  level('Liquidation', 'own', 110, 1),
  level('Plan entry', 'plan', 156, 7),
  level('Plan stop', 'plan', 138, 6),
  level('Plan target', 'plan', 182, 9),
  level('Gap, CME', 'gap', 170, 14),
]

/**
 * A count whose turns are `prices`, evenly spread in time, drawn zoomed out on the phone: the line
 * takes the plot left of the price labels, with a candle column under every part of it.
 */
function lay(prices: readonly number[], labels: readonly string[], levels: LevelLabel[]) {
  const waves = labels.map((label, i) => ({
    label,
    start: { ts: new Date(i * 86_400_000).toISOString(), price: prices[i]!, provisional: false },
    end: {
      ts: new Date((i + 1) * 86_400_000).toISOString(),
      price: prices[i + 1]!,
      provisional: i === labels.length - 1,
    },
    confirmed: i < labels.length - 1,
  }))
  const count = { ...base, waves, targets: [], invalidation: { ...base.invalidation, price: 0 } }
  const drawing = buildDrawing([count], count)

  const rows = prepareLevels(
    [
      ...levels,
      level('Invalid below', 'count', 104, 5),
      level('Target 1', 'count', 188, 9),
      level('Target 2', 'count', 196, 13),
    ],
    (p) => p.toFixed(0),
  )
  const toY = (price: number) => 100 + (200 - price) * 4.5
  const room = columnWidth(rows, WIDTH, measure) + 8
  const column = layoutColumn(
    rows,
    { width: WIDTH, height: HEIGHT, current: 160, toY, measure, reserved: [] },
    createColumn(rows.length),
  )
  const end = WIDTH - room
  const turns: Point[] = prices.map((p, i) => ({
    x: 4 + (i * (end - 4)) / labels.length,
    y: toY(p),
  }))
  /** The height of the price's path at a column of the pane. */
  const path = (x: number) => {
    const i = turns.findIndex((t) => t.x >= x)
    if (i < 1) return null
    const [a, b] = [turns[i - 1]!, turns[i]!]
    return a.y + ((b.y - a.y) * (x - a.x)) / (b.x - a.x)
  }
  const covers = (box: Box) => {
    for (let x = box.x; x <= box.x + box.w; x += 2) {
      const y = path(x)
      if (y !== null && y > box.y - 8 && y < box.y + box.h + 8) return true
    }
    return false
  }
  const day = (time: number) => time / 86_400
  const spots = countSpots(
    drawing,
    { at: (time) => turns[day(time)] ?? null, end: () => undefined },
    true,
  )
  // The phone's two-line legend with "Details", "+N more labels" and the whole count's line.
  const reserved: Box[] = [
    { x: 8, y: 8, w: 240, h: 84 },
    { x: 8, y: HEIGHT - 40, w: 110, h: 20 },
    { x: 8, y: HEIGHT - 110, w: 300, h: 52 },
  ]
  const blocks = columnBlocks(rows, column, WIDTH)
  const out = layoutSpots(spots, {
    width: WIDTH,
    height: HEIGHT,
    measure,
    taken: [...reserved, ...blocks.taken],
    leaders: blocks.leaders,
    yielding: blocks.yielding,
    newest: { x: end - 12, y: 0, w: 24, h: HEIGHT },
    covers,
  })
  const columnBoxes = column.slots
    .slice(0, column.length)
    .filter((_, i) => !out.pushed.map((p) => blocks.yielding[p]!.slot).includes(i))
  return { out, names: count.waves.length, boxes: [...reserved, ...columnBoxes, ...out.placed] }
}

const near = (a: Box, b: Box) =>
  a.x < b.x + b.w + GAP && a.x + a.w + GAP > b.x && a.y < b.y + b.h + GAP && a.y + a.h + GAP > b.y

describe('the wave names of a count shown on a phone', () => {
  const counts = {
    'five waves': [
      [110, 130, 118, 176, 150, 162],
      ['1', '2', '3', '4', '5'],
    ],
    // A long first wave, then small turns close together at the newest end.
    'five waves crowded at the end': [
      [105, 180, 150, 168, 158, 161],
      ['1', '2', '3', '4', '5'],
    ],
    'a zigzag': [
      [190, 130, 165, 158],
      ['A', 'B', 'C'],
    ],
  } as const

  for (const [name, [prices, labels]] of Object.entries(counts)) {
    for (const [with_, levels] of [
      ['the price', [PRICE]],
      ['a position and a plan', [PRICE, ...MINE]],
    ] as const) {
      it(`places every one of ${name}, with ${with_}`, () => {
        const { out, names, boxes } = lay(prices, labels, [...levels])
        expect(out.lost).toEqual([])
        expect(out.placed).toHaveLength(names)
        for (const [i, a] of boxes.entries()) {
          for (const b of boxes.slice(i + 1)) {
            // The three reserved boxes and the column are not the spots' doing.
            if (out.placed.includes(a as never) || out.placed.includes(b as never))
              expect(near(a, b)).toBe(false)
          }
        }
      })
    }
  }
})
