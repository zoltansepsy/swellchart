import type { LevelLabel } from '@/features/chart/overlays/labels/types'
import type { Tone } from '@/features/chart/overlays/types'
import { planLabel } from '@/features/help/terms'
import { priceRange } from '@/features/plans/format'
import { lineView } from '@/features/plans/line'
import { formatBasis } from '@/features/scenarios/notation'
import { pctFrom } from '@/features/scenarios/format'
import { formatPct, formatPrice } from '@/lib/format'
import { SETUP_NAMES, type Plan } from '@/lib/plans'

/** Which prices a chart shows: the perpetual's, or the analysed series' equivalents. */
export type PlanSeries = 'perp' | 'spot'

export function seriesFor(plan: Plan, chartKey: string): PlanSeries | null {
  if (chartKey === plan.instrument) return 'perp'
  return chartKey === plan.analysis_instrument ? 'spot' : null
}

const seconds = (iso: string) => Math.floor(Date.parse(iso) / 1000)

/** Where the drawing ends: the expiry of an open plan, the right edge (null) of a taken one. */
export function planEnd(plan: Plan): number | null {
  switch (plan.status) {
    case 'proposed':
    case 'armed':
      return seconds(plan.expires_at)
    case 'taken':
      return null
    default:
      return seconds(plan.status_changed_at ?? plan.expires_at)
  }
}

export interface PathPoint {
  /** Unix seconds of a bar's open. */
  time: number
  price: number
}

export interface PlanLine {
  id: string
  kind: 'entry' | 'stop' | 'liq'
  price: number
  tone: Tone
  dash: readonly number[]
  width: number
  /** A line that is not level: a moving entry. The last price holds to the drawing's end. */
  path?: readonly PathPoint[]
}

export interface PlanBand {
  id: string
  kind: 'zone' | 'target'
  low: number
  high: number
  tone: Tone
  alpha: number
}

export interface PlanDrawing {
  planId: number
  from: number
  to: number | null
  lines: PlanLine[]
  /** B, D and the first level: where a moving entry's line comes from. Not hoverable. */
  guide: readonly PathPoint[] | null
  bands: PlanBand[]
  /** The names of the levels, for the label layout; the lines and bands are drawn here. */
  levels: LevelLabel[]
  /** Entry, stop and first target; not the liquidation or later targets. */
  /** null: something else decides the scale (the phone). */
  autoscale: { min: number; max: number } | null
  /** Spot equivalents. */
  approximate: boolean
}

interface Levels {
  entry: number
  stop: number
  liq: number
  zone: [number, number] | null
  targets: [number, number][]
}

function levels(plan: Plan, series: PlanSeries): Levels {
  const zone = plan.entry.zone
  const sorted = (a: number, b: number): [number, number] => [Math.min(a, b), Math.max(a, b)]
  return {
    entry: plan.entry.price[series],
    stop: plan.stop.price[series],
    // The exchange liquidates on the perpetual; the spot level is that less the basis.
    liq: plan.sizing.liquidation_price - (series === 'spot' ? plan.basis : 0),
    zone: zone ? sorted(zone[0][series], zone[1][series]) : null,
    targets: plan.targets.slice(0, 3).map((t) => {
      const [a, b] = series === 'spot' ? t.zone_spot : t.zone
      return sorted(a, b)
    }),
  }
}

/** The entry per bar: all of them while it moves, else up to the bar it stopped at. */
function entryPath(plan: Plan, series: PlanSeries): PathPoint[] | undefined {
  const line = plan.entry.line
  if (!line || !lineView(plan)) return undefined
  const moving = plan.status === 'proposed'
  const last = Date.parse(line.at)
  return line.levels
    .filter((l) => moving || Date.parse(l.at) <= last)
    .map((l) => ({ time: seconds(l.at), price: l.price[series] }))
}

function guidePath(plan: Plan, series: PlanSeries): PathPoint[] | null {
  const line = plan.entry.line
  const first = lineView(plan)?.first
  if (!line || !first) return null
  return [line.b, line.d, first].map((l) => ({ time: seconds(l.at), price: l.price[series] }))
}

export function planDrawing(plan: Plan, series: PlanSeries): PlanDrawing {
  const l = levels(plan, series)
  const approximate = series === 'spot'
  const side: Tone = plan.side === 'long' ? 'bull' : 'bear'
  const id = (part: string) => `plan:${plan.id}:${part}`

  const lines: PlanLine[] = [
    {
      id: id('entry'),
      kind: 'entry',
      price: l.entry,
      tone: side,
      dash: [],
      width: 1.5,
      path: entryPath(plan, series),
    },
    {
      id: id('stop'),
      kind: 'stop',
      price: l.stop,
      tone: 'invalidation',
      dash: [6, 4],
      width: 1.5,
    },
    {
      id: id('liq'),
      kind: 'liq',
      price: l.liq,
      tone: 'invalidation',
      dash: [2, 3],
      width: 1,
    },
  ]
  const bands: PlanBand[] = []
  if (l.zone) {
    bands.push({
      id: id('zone'),
      kind: 'zone',
      low: l.zone[0],
      high: l.zone[1],
      tone: side,
      alpha: 0.1,
    })
  }
  l.targets.forEach(([low, high], i) => {
    bands.push({
      id: id(`t${i + 1}`),
      kind: 'target',
      low,
      high,
      tone: 'target',
      alpha: 0.12,
    })
  })

  const first = l.targets[0]
  const level = (
    part: string,
    price: number,
    tone: Tone,
    rank: number,
    text: string,
    short = text,
  ): LevelLabel => ({
    id: id(part),
    kind: 'plan',
    price,
    text,
    short,
    tone,
    rank,
    // Of a plan only the stop must stay; the rest gives way to the price and the invalid level.
    keep: part === 'stop',
    group: `plan:${plan.id}`,
  })
  const names = [
    level('entry', l.entry, side, 7, planLabel('entry', approximate)),
    level('stop', l.stop, 'invalidation', 6, planLabel('stop', approximate)),
    // The exchange's price, estimated: ≈ on either series.
    level(
      'liq',
      l.liq,
      'invalidation',
      8,
      planLabel('liquidation', true),
      planLabel('liquidation', true, true),
    ),
    // At the edge of the area the price gets to first.
    ...l.targets.map(([low, high], i) => {
      const name = planLabel(i + 1, approximate)
      const rr = plan.targets[i]!.reward_to_risk.toFixed(1)
      const near = plan.side === 'long' ? low : high
      return level(`t${i + 1}`, near, 'target', 9, `${name}, ${rr}R`, name)
    }),
  ]

  const path = lines[0]!.path?.map((point) => point.price) ?? []
  const inView = [l.entry, l.stop, ...(l.zone ?? []), ...(first ?? []), ...path]
  return {
    planId: plan.id,
    from: seconds(plan.as_of),
    to: planEnd(plan),
    lines,
    guide: guidePath(plan, series),
    bands,
    levels: names,
    autoscale: { min: Math.min(...inView), max: Math.max(...inView) },
    approximate,
  }
}

/** The screen reader's sentence for what is drawn. */
export function planSummary(plan: Plan, series: PlanSeries, decimals: number): string {
  const l = levels(plan, series)
  const p = (n: number) => formatPrice(n, decimals)
  const setup = SETUP_NAMES[plan.setup_type]
  const first = l.targets[0]
  const [near, far] = first ? (plan.side === 'long' ? first : [first[1], first[0]]) : []
  const target = first ? `, first target ${priceRange(near!, far!, p, ' to ')}` : ''
  const moving = lineView(plan)?.moving ? ', moving with the B–D line' : ''
  return (
    `Trade plan ${plan.id} drawn: ${plan.side}, ${setup.charAt(0).toLowerCase()}${setup.slice(1)}, ` +
    `entry ${p(l.entry)}${moving}, stop ${p(l.stop)}${target}, liquidation about ${p(l.liq)}.` +
    (series === 'spot' ? ' Levels are the approximate spot equivalents.' : '')
  )
}

export function parsePlanHit(id: unknown): { planId: number; part: string } | null {
  if (typeof id !== 'string') return null
  const m = /^plan:(\d+):(entry|stop|liq|zone|t[123])$/.exec(id)
  return m ? { planId: Number(m[1]), part: m[2]! } : null
}

/** The hover card's lines: what the level is, its price, why, and how far it is. */
export function describePlanHit(
  plan: Plan,
  series: PlanSeries,
  part: string,
  lastClose: number | null,
  decimals: number,
): string[] {
  const other: PlanSeries = series === 'perp' ? 'spot' : 'perp'
  const here = levels(plan, series)
  const there = levels(plan, other)
  const p = (n: number) => formatPrice(n, decimals)
  const otherName = other === 'spot' ? 'spot' : 'perpetual'
  const both = (a: number, b: number) => `${p(a)} (≈ ${p(b)} ${otherName})`
  const zone = (a: [number, number], b: [number, number]) =>
    `${priceRange(a[0], a[1], p)} (≈ ${priceRange(b[0], b[1], p)} ${otherName})`

  let name: string
  let price: string
  let why: string
  let level: number
  if (part === 'entry') {
    name = 'Entry'
    price = both(here.entry, there.entry)
    why = plan.entry.rule
    level = here.entry
  } else if (part === 'stop') {
    name = 'Stop'
    price = both(here.stop, there.stop)
    why = `Invalidation ${p(plan.stop.invalidation[series])} (${plan.stop.rule}) plus a buffer`
    level = here.stop
  } else if (part === 'liq') {
    name = 'Liquidation'
    price = both(here.liq, there.liq)
    why = `Approximate, isolated margin at ${Number(plan.sizing.leverage.toFixed(2))}×`
    level = here.liq
  } else if (part === 'zone') {
    if (!here.zone || !there.zone) return []
    name = 'Entry zone'
    price = zone(here.zone, there.zone)
    why = plan.entry.rule
    level = here.entry
  } else {
    const i = Number(part.slice(1)) - 1
    const target = plan.targets[i]
    if (!target || !here.targets[i] || !there.targets[i]) return []
    name = `Target ${i + 1}`
    price = zone(here.targets[i], there.targets[i])
    why = `${target.basis.map((b) => formatBasis(b, plan.scenario.degree)).join(', ')} · ${target.reward_to_risk.toFixed(1)}R`
    level = here.targets[i][plan.side === 'long' ? 0 : 1]
  }
  const lines = [`Plan #${plan.id} · ${name}`, price, why]
  if (part === 'entry' && lineView(plan)?.moving) {
    lines.push('This is the price for the current bar')
  }
  if (lastClose) lines.push(`${formatPct(pctFrom(level, lastClose), 1)} from the last close`)
  return lines
}
