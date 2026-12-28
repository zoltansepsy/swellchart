import type { UTCTimestamp } from 'lightweight-charts'

import { label as termLabel } from '@/features/help/terms'
import type { LevelLabel } from '@/features/chart/overlays/labels/types'
import { targetReached } from '@/features/scenarios/plain'
import type { Zone } from '@/features/chart/overlays/ZonePrimitive'
import type { ReadoutLevel, Tone } from '@/features/chart/overlays/types'
import {
  hasLevel,
  inProgressIndex,
  likelihoodText,
  NO_LEVEL,
  patternName,
  pctFrom,
  scenarioTitle,
  toneForRank,
  triggerWord,
} from '@/features/scenarios/format'
import { invalidLabel, targetLabel as targetName } from '@/features/help/terms'
import { degreeLabel, formatWaveRefs, targetLabel } from '@/features/scenarios/notation'
import type { Scenario } from '@/lib/contract'
import { formatPct, formatPrice } from '@/lib/format'

/** What is drawn for the wave counts, as plain data: no canvas, so tests can read it. */

export const MAX_TARGETS = 3

export const toTime = (iso: string) => Math.floor(Date.parse(iso) / 1000) as UTCTimestamp

export interface PointDraw {
  id: string
  time: UTCTimestamp
  price: number
  /** In the degree's notation, for pills. */
  label: string
  /** The engine's bare label, for speech. */
  plain: string
  side: 'above' | 'below'
  hollow: boolean
}

export interface CountDraw {
  id: string
  rank: number | null
  tone: Tone
  highlighted: boolean
  start: { time: UTCTimestamp; price: number }
  points: PointDraw[]
  /** Index in `points` of the wave in progress, or null for a complete count. */
  live: number | null
}

export interface InvalidationDraw {
  id: string
  from: UTCTimestamp
  price: number
  /** Which side of the level ends the count. */
  side: 'below' | 'above'
}

export interface ScenarioDrawing {
  /** Ghosts first, the highlighted count last (drawn on top). */
  counts: CountDraw[]
  invalidation: InvalidationDraw | null
  zones: Zone[]
  /** The names of the invalidation level and the targets, for the label layout. */
  levels: LevelLabel[]
}

export type LiveEnd = { time: UTCTimestamp; price: number }

const finite = (n: number | null | undefined): n is number =>
  typeof n === 'number' && Number.isFinite(n)

function buildCount(s: Scenario, highlighted: boolean): CountDraw | null {
  const first = s.waves[0]
  if (!first || !first.start.ts || !finite(first.start.price)) return null
  const points: PointDraw[] = []
  for (let i = 0; i < s.waves.length; i++) {
    const w = s.waves[i]!
    if (!w.start.ts || !finite(w.start.price) || !w.end.ts || !finite(w.end.price)) return null
    points.push({
      id: `scn|${s.scenario_id}|w${i}`,
      time: toTime(w.end.ts),
      price: w.end.price,
      label: degreeLabel(w.label, s.degree),
      plain: w.label,
      side: w.end.price > w.start.price ? 'above' : 'below',
      hollow: w.end.provisional === true || w.confirmed === false,
    })
  }
  const live = inProgressIndex(s)
  return {
    id: s.scenario_id,
    rank: s.rank ?? null,
    tone: toneForRank(s.rank),
    highlighted,
    start: { time: toTime(first.start.ts), price: first.start.price },
    points,
    live: live === -1 ? null : live,
  }
}

/**
 * The side the count breaks on: where its level lies from the end of the wave in progress (or of
 * the count). The stored end, so that a tick never turns the word round.
 */
export function invalidationSide(s: Scenario): 'below' | 'above' {
  const i = inProgressIndex(s)
  const wave = i === -1 ? s.waves.at(-1) : s.waves[i]
  const level = s.invalidation.price
  const end = wave?.end.price
  const from = finite(end) && end !== level ? end : wave?.start.price
  return finite(from) && level > from ? 'above' : 'below'
}

/** The start of the wave in progress (or the end of a complete count), where levels begin. */
function levelStart(s: Scenario): { time: UTCTimestamp; price: number } | null {
  const i = inProgressIndex(s)
  // A complete count has no wave in progress: its levels begin where its last wave ended.
  if (i === -1) {
    const end = s.waves.at(-1)?.end
    if (!end?.ts || !finite(end.price)) return null
    return { time: toTime(end.ts), price: end.price }
  }
  const w = s.waves[i]
  if (!w?.start.ts || !finite(w.start.price)) return null
  return { time: toTime(w.start.ts), price: w.start.price }
}

/**
 * A target area's two edges, the near one first: the edge nearer where the count's levels begin,
 * which the price gets to first. The snapshot fixes it, so it never moves on a tick. The name on
 * the chart, the legend and the card all give this one, as the plan card does.
 */
function edges(zone: readonly [number, number], origin: number | undefined): [number, number] {
  const low = Math.min(...zone)
  const high = Math.max(...zone)
  return origin === undefined || Math.abs(low - origin) <= Math.abs(high - origin)
    ? [low, high]
    : [high, low]
}

/** The edge of target `n` that price gets to first. */
export function targetEdge(s: Scenario, n: number): number {
  return edges(s.targets[n]!.zone, levelStart(s)?.price)[0]
}

export function buildDrawing(
  shown: readonly Scenario[],
  highlighted: Scenario | null,
  /** Targets not to draw, by place from 0: a phone leaves those already passed. */
  passed: ReadonlySet<number> = new Set(),
  /** A phone: little room for labels. */
  small = false,
): ScenarioDrawing {
  const id = highlighted?.scenario_id
  const ghosts: CountDraw[] = []
  let top: CountDraw | null = null
  for (const s of shown) {
    const draw = buildCount(s, s.scenario_id === id)
    if (!draw) continue
    if (draw.highlighted) top = draw
    else ghosts.push(draw)
  }
  const counts = top ? [...ghosts, top] : ghosts

  let invalidation: InvalidationDraw | null = null
  const zones: Zone[] = []
  const levels: LevelLabel[] = []
  const origin = highlighted && top ? levelStart(highlighted) : null
  if (highlighted && origin) {
    const group = `scn:${highlighted.scenario_id}`
    // A level at or below zero is no price: no line and no name.
    if (hasLevel(highlighted.invalidation.price)) {
      const side = invalidationSide(highlighted)
      invalidation = {
        id: `scn|${highlighted.scenario_id}|inv`,
        from: origin.time,
        price: highlighted.invalidation.price,
        side,
      }
      levels.push({
        id: invalidation.id,
        kind: 'count',
        price: invalidation.price,
        text: invalidLabel(side),
        short: invalidLabel(side),
        tone: 'invalidation',
        // On a phone the cancel level and the next target never go behind "more labels".
        rank: small ? 0.6 : 5,
        keep: small,
        group,
        line: 'dashed',
        // From its wave on, not across the whole pane.
        from: invalidation.from,
        lineWidth: 1.5,
      })
    }
    const next = highlighted.targets.findIndex((_, i) => !passed.has(i))
    highlighted.targets.slice(0, MAX_TARGETS).forEach((t, i) => {
      if (passed.has(i)) return
      const [a, b] = t.zone
      const low = Math.min(a, b)
      const high = Math.max(a, b)
      const id = `scn|${highlighted.scenario_id}|t${i}`
      zones.push({
        id,
        from: origin.time,
        to: null,
        low,
        high,
        tone: 'target',
        fillAlpha: 0.1,
      })
      const [near] = edges(t.zone, origin.price)
      levels.push({
        id,
        kind: 'count',
        price: near,
        text: targetName(i + 1),
        short: targetName(i + 1),
        tone: 'target',
        ...(small && i === next ? { rank: 0.7, keep: true } : { rank: i === 0 ? 9 : 13 }),
        group,
      })
    })
  }
  return { counts, invalidation, zones, levels }
}

/**
 * Where the wave in progress really ends: the engine leaves the in-progress end out of its
 * fingerprint, so a stored end can lag the market. Only counts whose most extreme bar since the
 * stored end's bar is beyond the stored end appear in the result.
 */
export function liveEnds(
  d: ScenarioDrawing,
  extremeSince: (time: number, side: 'high' | 'low') => LiveEnd | null,
): ReadonlyMap<string, LiveEnd> {
  const out = new Map<string, LiveEnd>()
  for (const c of d.counts) {
    if (c.live === null) continue
    const end = c.points[c.live]!
    // From the stored end's bar: the engine's provisional end is the extreme since there, not since
    // the wave began (a wave that groups sub-legs has an earlier extreme the engine passed over).
    const extreme = extremeSince(end.time, end.side === 'above' ? 'high' : 'low')
    if (!extreme) continue
    if (end.side === 'above' ? extreme.price > end.price : extreme.price < end.price)
      out.set(c.id, extreme)
  }
  return out
}

/** The target whose near edge is nearest to `ref`, as a readout level at that edge. */
export function nearestTarget(
  s: Scenario,
  ref: number,
  /** Targets price has been at, by place from 0: they are not the next one any more. */
  reached: ReadonlySet<number> = new Set(),
): ReadoutLevel | null {
  let best: { level: ReadoutLevel; gap: number } | null = null
  const targets = s.targets.slice(0, MAX_TARGETS)
  const origin = levelStart(s)?.price
  for (let i = 0; i < targets.length; i++) {
    if (reached.has(i)) continue
    const [price] = edges(targets[i]!.zone, origin)
    const gap = Math.abs(price - ref)
    if (!best || gap < best.gap) best = { level: { price, label: targetName(i + 1) }, gap }
  }
  return best?.level ?? null
}

/** One sentence for the screen-reader summary; plain labels, no glyphs. */
export function summarySentence(
  s: Scenario | null,
  total: number,
  decimals: number,
): string | null {
  if (!s) return null
  const p = (n: number) => formatPrice(n, decimals)
  const parts = [
    `Wave count ${s.rank ?? 1} of ${total}: ${patternName(s.pattern).toLowerCase()} ${s.direction}, ${s.position}.`,
    hasLevel(s.invalidation.price)
      ? `Invalidation ${p(s.invalidation.price)} (${triggerWord(s.invalidation.trigger)}).`
      : `Invalidation: ${NO_LEVEL}.`,
    ...s.targets.slice(0, MAX_TARGETS).map((t, i) => {
      const [near, far] = edges(t.zone, levelStart(s)?.price).map(p)
      return `Target ${i + 1}: ${near === far ? near : `from ${near} to ${far}`}.`
    }),
  ]
  return parts.join(' ')
}

const OBJECT_PART = /^(?:line|inv|w\d+|t\d+)$/

/** `scn|<scenario id>|<part>` → its parts, or null for anything else. */
export function parseObjectId(id: unknown): { scenarioId: string; part: string } | null {
  if (typeof id !== 'string' || !id.startsWith('scn|')) return null
  const last = id.lastIndexOf('|')
  if (last <= 4) return null
  const part = id.slice(last + 1)
  if (!OBJECT_PART.test(part)) return null
  return { scenarioId: id.slice(4, last), part }
}

/** The card of a hit id: its name first, then one fact to a line. */
export function describeObject(
  id: string,
  shown: readonly Scenario[],
  decimals: number,
  lastClose: number | null = null,
): string[] | null {
  const parsed = parseObjectId(id)
  if (!parsed) return null
  const s = shown.find((x) => x.scenario_id === parsed.scenarioId)
  if (!s) return null
  const p = (n: number) => formatPrice(n, decimals)
  const away = (n: number) =>
    lastClose === null ? [] : [`${formatPct(pctFrom(n, lastClose), 1)} from the last close`]
  const { part } = parsed
  if (part === 'line')
    return [
      s.rank === null ? scenarioTitle(s) : `Count ${s.rank} · ${scenarioTitle(s)}`,
      likelihoodText(s.relative_confidence),
      'click to inspect',
    ]
  if (part === 'inv') {
    if (!hasLevel(s.invalidation.price)) return null
    return [
      invalidLabel(invalidationSide(s)),
      `Level ${p(s.invalidation.price)}`,
      formatWaveRefs(s.invalidation.rule, s.degree),
      triggerWord(s.invalidation.trigger),
      ...away(s.invalidation.price),
    ]
  }
  const n = Number(part.slice(1))
  if (part.startsWith('w')) {
    const w = s.waves[n]
    if (!w || !finite(w.end.price)) return null
    const hollow = w.end.provisional === true || w.confirmed === false
    return [
      `Wave ${degreeLabel(w.label, s.degree)}`,
      p(w.end.price),
      ...(hollow ? ['provisional'] : []),
    ]
  }
  const t = s.targets[n]
  if (!t) return null
  const [near, far] = edges(t.zone, levelStart(s)?.price)
  const [, ...basis] = targetLabel(n, t.basis, s.degree).split(' · ')
  // The chart's close is the live one, so it is newer than the count.
  const last = lastClose === null ? null : { price: lastClose, closedAt: Date.now() }
  return [
    targetName(n + 1),
    p(near) === p(far) ? p(near) : `From ${p(near)} to ${p(far)}`,
    ...basis,
    ...(targetReached(s, t.zone, last) ? [termLabel('target-passed')] : []),
    // To the edge named first; inside the area there is no distance to give.
    ...(lastClose !== null && (lastClose - near) * (lastClose - far) > 0 ? away(near) : []),
  ]
}
