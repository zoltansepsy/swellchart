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
  /** Where the name's middle stands: at its mark, or beside it when two would touch. */
  at: number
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
/** The narrowest ruler (the inspector less its padding), for the label lanes. */
export const ASSUMED_WIDTH = 280
export const MIN_GAP = 4

/** The estimated width of a 12 px label. */
export const labelWidth = (label: string) => label.length * 7.2 + 4

const TARGET_KEYS = ['t1', 't2', 't3'] as const

type Mark = Omit<RulerMark, 'lane' | 'at'>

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

/**
 * Two rows of names that never touch: a name goes to its row, else to the other one, else a target
 * goes without (the folds hold its figures). The liquidation, stop and entry are always named: where
 * the entry has no room of its own, it shares the lower row with the stop, side by side under their
 * two marks.
 */
function assignLanes(marks: readonly Mark[]): RulerMark[] {
  const gap = MIN_GAP / ASSUMED_WIDTH
  const rows: [number, number][][] = [[], []]
  const placed = new Map<MarkKey, { lane: 0 | 1 | null; start: number; width: number }>()
  // Names are centred on their mark and kept inside the ruler.
  const inside = (start: number, width: number) => Math.min(Math.max(start, 0), 1 - width)
  const free = (lane: 0 | 1, start: number, width: number) =>
    rows[lane]!.every(([a, b]) => start + width + gap <= a + 1e-9 || start + 1e-9 >= b + gap)
  const put = (key: MarkKey, lane: 0 | 1 | null, start: number, width: number) => {
    if (lane !== null) rows[lane]!.push([start, start + width])
    placed.set(key, { lane, start, width })
  }
  for (const [key, first] of PLACING) {
    const mark = marks.find((m) => m.key === key)
    if (!mark) continue
    const width = labelWidth(mark.label) / ASSUMED_WIDTH
    const wanted = inside(mark.x - width / 2, width)
    const lane = ([first, first === 0 ? 1 : 0] as const).find((l) => free(l, wanted, width))
    const stop = placed.get('stop')
    if (lane === undefined && key === 'entry' && stop) {
      const pair = stop.width + gap + width
      const middle = (marks.find((m) => m.key === 'stop')!.x + mark.x) / 2
      const start = inside(middle - pair / 2, pair)
      rows[1] = []
      put('stop', 1, start, stop.width)
      put('entry', 1, start + stop.width + gap, width)
    } else {
      put(key, lane ?? null, wanted, width)
    }
  }
  return marks
    .map((m) => {
      const { lane, start, width } = placed.get(m.key)!
      return { ...m, lane, at: start + width / 2 }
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

export function rulerModel(plan: Plan, decimals: number): RulerModel {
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
    marks: assignLanes(marks),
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
