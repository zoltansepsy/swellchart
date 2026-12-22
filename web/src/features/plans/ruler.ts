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
  /** 0 above the track, 1 and 2 below it. */
  lane: 0 | 1 | 2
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

/** The estimated width of an 11 px label. */
export const labelWidth = (label: string) => label.length * 7 + 8

const TARGET_KEYS = ['t1', 't2', 't3'] as const

/** Each label goes into the first lane it does not overlap, else the lane with the most room. */
function assignLanes(marks: Omit<RulerMark, 'lane'>[]): RulerMark[] {
  const ends = [-Infinity, -Infinity, -Infinity]
  return [...marks]
    .sort((a, b) => a.x - b.x)
    .map((mark) => {
      const width = labelWidth(mark.label) / ASSUMED_WIDTH
      // Labels are centred on their mark and kept inside the ruler.
      const start = Math.min(Math.max(mark.x - width / 2, 0), 1 - width)
      let lane = ends.findIndex((end) => end + MIN_GAP / ASSUMED_WIDTH <= start)
      if (lane === -1) lane = ends.indexOf(Math.min(...ends))
      ends[lane] = start + width
      return { ...mark, lane: lane as 0 | 1 | 2 }
    })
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
  const marks: Omit<RulerMark, 'lane'>[] = [
    { key: 'liq', x: liqX, label: liqOffScale ? 'Liq ←' : 'Liq', price: liq },
    { key: 'stop', x: x(u(stop)), label: 'Stop', price: stop },
    { key: 'entry', x: x(0), label: 'Entry', price: E },
    ...targetU.map(([lo, hi], i) => ({
      key: TARGET_KEYS[i]!,
      x: x((lo + hi) / 2),
      label: `T${i + 1}`,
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
