import { label as termLabel, targetLabel } from '@/features/help/terms'
import { formatPct, formatPrice } from '@/lib/format'
import { pctFrom } from '@/features/scenarios/format'
import { liqMultiple, priceRange } from '@/features/plans/format'
import { lineView } from '@/features/plans/line'
import type { Plan } from '@/lib/plans'
import type { Side } from '@/lib/sizing'

/**
 * The geometry of the risk ruler (spec: UI › Interaction). The liquidation, stop, entry and up to
 * three targets on one linear scale that runs from the loss side (left) to the profit side
 * (right) for longs and shorts alike. All prices are the perpetual's.
 */

export type MarkKey = 'liq' | 'stop' | 'entry' | 't1' | 't2' | 't3'

export interface RulerMark {
  key: MarkKey
  /** 0 (left) to 1. */
  x: number
  label: string
  price: number
  /** 0 above the track, 1 below it; null: no room, so the line stands without its name. */
  lane: 0 | 1 | null
  /** The name's left edge and width, in pixels of the ruler. */
  start: number
  width: number
  /** The name is not plainly its mark's by where it stands, so a short line ties the two. */
  tick: boolean
}

export interface RulerSpan {
  x1: number
  x2: number
}

export interface RulerModel {
  side: Side
  marks: RulerMark[]
  zone: RulerSpan | null
  targets: RulerSpan[]
  /** Stop to entry. */
  risk: RulerSpan
  /** Entry to the near edge of the first target. */
  reward: RulerSpan | null
  /** Liquidation to stop, drawn dotted. */
  liqGap: RulerSpan
  liqOffScale: boolean
  breakX: number | null
  description: string
}

const PAD = 0.03
export const OFF_SCALE_START = 0.12
const END = 1 - PAD
/** The narrowest ruler (the inspector less its padding), used until the ruler has been measured. */
export const NARROWEST_WIDTH = 280
export const MIN_GAP = 4

/** The estimated width of a 12 px label. */
export const labelWidth = (label: string) => label.length * 7.2 + 4

const TARGET_KEYS = ['t1', 't2', 't3'] as const

type Mark = Omit<RulerMark, 'lane' | 'start' | 'width' | 'tick'>

/**
 * Which names are placed first, and the row each goes to first. The liquidation, at the left end,
 * comes first so that nothing pushes its name away from it; the far targets lose theirs first.
 */
const PLACING: readonly (readonly [MarkKey, 0 | 1])[] = [
  ['liq', 0],
  ['stop', 1],
  ['entry', 0],
  ['t1', 1],
  ['t2', 0],
  ['t3', 1],
]

interface Placed {
  key: MarkKey
  lane: 0 | 1
  start: number
  width: number
}

/**
 * Two rows of names that never touch, on a ruler `ruler` pixels wide. A name stands centred on its
 * own mark, kept inside the ruler; else in the other row, else as near its mark as there is room
 * (never past a neighbour whose mark is on the other side). The liquidation, stop and entry are
 * always named: where the entry has no room, it shares the lower row with the stop, side by side
 * around the middle of their two marks. A target that still does not fit goes without.
 */
function assignLanes(marks: readonly Mark[], ruler: number): RulerMark[] {
  const at = (key: MarkKey) => marks.find((m) => m.key === key)!.x * ruler
  let placed: Placed[] = []
  const inside = (start: number, width: number) => Math.min(Math.max(start, 0), ruler - width)
  const free = (name: Placed) =>
    placed.every(
      (o) =>
        o.lane !== name.lane ||
        name.start + name.width + MIN_GAP <= o.start + 1e-6 ||
        name.start + 1e-6 >= o.start + o.width + MIN_GAP,
    )
  const inOrder = (name: Placed) =>
    placed.every((o) => o.lane !== name.lane || o.start < name.start === at(o.key) < at(name.key))

  /** At the ruler's end: the targets of a row move left together to let one more in. */
  const squeeze = (added: Placed): Placed[] | null => {
    const moving = [...placed.filter((o) => o.lane === added.lane && o.key[0] === 't'), added]
      .map((o) => ({ ...o }))
      .sort((a, b) => at(b.key) - at(a.key))
    let limit = ruler
    for (const name of moving) {
      name.start = Math.min(inside(at(name.key) - name.width / 2, name.width), limit - name.width)
      limit = name.start - MIN_GAP
      const moved = Math.abs(name.start + name.width / 2 - at(name.key))
      if (name.start < 0 || moved > name.width + MIN_GAP) return null
    }
    const rest = placed.filter((o) => !moving.some((m) => m.key === o.key))
    const all = [...rest, ...moving]
    const clear = moving.every((m) =>
      rest.every(
        (o) =>
          o.lane !== m.lane ||
          m.start + m.width + MIN_GAP <= o.start + 1e-6 ||
          m.start + 1e-6 >= o.start + o.width + MIN_GAP,
      ),
    )
    return clear ? all : null
  }

  for (const [key, first] of PLACING) {
    if (!marks.some((m) => m.key === key)) continue
    const width = labelWidth(marks.find((m) => m.key === key)!.label)
    const x = at(key)
    const lanes = [first, first === 0 ? 1 : 0] as const
    const centred = lanes
      .map((lane) => ({ key, lane, width, start: inside(x - width / 2, width) }))
      .find(free)
    if (centred) {
      placed.push(centred)
      continue
    }
    const stop = placed.find((p) => p.key === 'stop')
    if (key === 'entry' && stop) {
      const pair = stop.width + MIN_GAP + width
      const start = inside((at('stop') + x) / 2 - pair / 2, pair)
      placed = placed.filter((p) => p !== stop)
      placed.push(
        { ...stop, lane: 1, start },
        { key, lane: 1, width, start: start + stop.width + MIN_GAP },
      )
      continue
    }
    // Beside a name that is in the way, at most a name's width from its own mark.
    const distance = (n: Placed) => Math.abs(n.start + n.width / 2 - x)
    const beside = lanes
      .flatMap((lane) =>
        placed
          .filter((o) => o.lane === lane)
          .flatMap((o) => [o.start + o.width + MIN_GAP, o.start - MIN_GAP - width])
          .map((start) => ({ key, lane, width, start: inside(start, width) })),
      )
      .filter((n) => free(n) && inOrder(n) && distance(n) <= width + MIN_GAP)
      .sort((a, b) => distance(a) - distance(b))[0]
    if (beside) placed.push(beside)
    else if (key.startsWith('t')) {
      const squeezed = lanes.map((lane) => squeeze({ key, lane, width, start: 0 })).find(Boolean)
      if (squeezed) placed = squeezed
    }
  }

  return marks
    .map((m): RulerMark => {
      const name = placed.find((p) => p.key === m.key)
      if (!name) return { ...m, lane: null, start: 0, width: 0, tick: false }
      const { lane, start, width } = name
      const centre = start + width / 2
      const x = m.x * ruler
      const nearest = marks.every(
        (o) => o.key === m.key || Math.abs(o.x * ruler - centre) > Math.abs(x - centre),
      )
      const over = x >= start && x <= start + width
      return { ...m, lane, start, width, tick: !(nearest && over) }
    })
    .sort((a, b) => a.x - b.x)
}

function description(plan: Plan, decimals: number, liqOffScale: boolean): string {
  const e = plan.entry.price.perp
  const p = (n: number) => formatPrice(n, decimals)
  const pct = (n: number) => formatPct(pctFrom(n, e), 2)
  const liq = plan.sizing.liquidation_price
  const targets = plan.targets.slice(0, 3).map((t, i) => {
    const near = plan.side === 'long' ? Math.min(...t.zone) : Math.max(...t.zone)
    const far = plan.side === 'long' ? Math.max(...t.zone) : Math.min(...t.zone)
    return `target ${i + 1} ${priceRange(near, far, p, ' to ')} (${pct(near)})`
  })
  return (
    `Risk ruler, ${plan.side}, loss side to profit side: ` +
    [
      `liquidation ≈${p(liq)} (${pct(liq)} from entry${liqOffScale ? ', off scale' : ''})`,
      `stop ${p(plan.stop.price.perp)} (${pct(plan.stop.price.perp)})`,
      `entry ${p(e)}${lineView(plan)?.moving ? ', moving with the B–D line' : ''}`,
      ...targets,
    ].join(', ') +
    `. The liquidation is ${liqMultiple(plan).toFixed(1)} times as far as the stop.`
  )
}

/** `width` is the ruler's in pixels: the names are placed for it. */
export function rulerModel(plan: Plan, decimals: number, width = NARROWEST_WIDTH): RulerModel {
  const dir = plan.side === 'long' ? 1 : -1
  const E = plan.entry.price.perp
  const u = (price: number) => (price - E) * dir
  const stop = plan.stop.price.perp
  const liq = plan.sizing.liquidation_price
  const zoneU = plan.entry.zone ? plan.entry.zone.map((z) => u(z.perp)) : []
  const targetU = plan.targets.slice(0, 3).map((t) => {
    const [a, b] = t.zone.map(u) as [number, number]
    return [Math.min(a, b), Math.max(a, b)] as const
  })

  const uLo = Math.min(u(stop), ...zoneU)
  let uHi = Math.max(0, ...zoneU, ...targetU.map(([, hi]) => hi))
  if (targetU.length === 0) uHi = Math.max(uHi, -u(stop))
  const core = uHi - uLo || 1

  const liqOffScale = u(stop) - u(liq) > core
  const uMin = liqOffScale ? uLo : u(liq)
  const from = liqOffScale ? OFF_SCALE_START : PAD
  const span = liqOffScale ? core : uHi - uMin || 1
  const x = (v: number) => from + ((v - uMin) / span) * (END - from)
  const range = (values: readonly number[]): RulerSpan => ({
    x1: x(Math.min(...values)),
    x2: x(Math.max(...values)),
  })

  const liqX = liqOffScale ? PAD : x(u(liq))
  const marks: Mark[] = [
    { key: 'liq', x: liqX, label: termLabel('liquidation'), price: liq },
    { key: 'stop', x: x(u(stop)), label: termLabel('stop'), price: stop },
    { key: 'entry', x: x(0), label: termLabel('entry'), price: E },
    ...targetU.map(([lo, hi], i) => ({
      key: TARGET_KEYS[i]!,
      x: x((lo + hi) / 2),
      label: targetLabel(i + 1),
      price: (plan.targets[i]!.zone[0] + plan.targets[i]!.zone[1]) / 2,
    })),
  ]

  return {
    side: plan.side,
    marks: assignLanes(marks, width),
    zone: zoneU.length ? range(zoneU) : null,
    targets: targetU.map((t) => range(t)),
    risk: range([u(stop), 0]),
    reward: targetU[0] ? range([0, targetU[0][0]]) : null,
    liqGap: { x1: liqX, x2: x(u(stop)) },
    liqOffScale,
    breakX: liqOffScale ? (PAD + OFF_SCALE_START) / 2 : null,
    description: description(plan, decimals, liqOffScale),
  }
}
