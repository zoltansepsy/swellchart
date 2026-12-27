import type { ScenarioDetail, ScenarioEvent } from '@/features/scenarios/api'
import { levelText, likelihoodText, statusLabel, triggerWord } from '@/features/scenarios/format'
import { capitalize, formatWaveRefs } from '@/features/scenarios/notation'
import type { Degree, Scenario, ScenarioStatus } from '@/lib/contract'
import { basisWords, ruleWords, type Side } from '@/features/scenarios/plain'
import { formatPrice } from '@/lib/format'

export type Change =
  | { kind: 'created'; rank: number | null }
  | { kind: 'rank'; from: number | null; to: number | null }
  | { kind: 'status'; from: ScenarioStatus | null; to: ScenarioStatus | null }
  | { kind: 'position'; to: string }
  | { kind: 'invalidation'; from: number; to: number }
  | { kind: 'targets' }
  | { kind: 'likelihood'; from: number; to: number }

export type TimelineEntry =
  | { kind: 'snapshot'; at: string; changes: Change[] }
  | { kind: 'event'; at: string; event: ScenarioEvent }
  | { kind: 'left'; at: string }

const LIKELIHOOD_STEP = 0.01
const FINAL_STATUSES: ReadonlySet<ScenarioStatus> = new Set(['invalidated', 'superseded'])

function sameTargets(a: Scenario, b: Scenario): boolean {
  if (a.targets.length !== b.targets.length) return false
  return a.targets.every((t, i) => {
    const o = b.targets[i]!
    return t.zone[0] === o.zone[0] && t.zone[1] === o.zone[1]
  })
}

function changesBetween(prev: Scenario | null, next: Scenario): Change[] {
  const rank = next.rank ?? null
  if (!prev) return [{ kind: 'created', rank }]
  const out: Change[] = []
  const prevRank = prev.rank ?? null
  const prevStatus = prev.status ?? null
  const status = next.status ?? null
  // A count that ended (invalidated, superseded) has no rank; a completed one keeps its rank (#50); the status change already says so.
  const ended = status !== null && FINAL_STATUSES.has(status)
  if (prevRank !== rank && !ended) out.push({ kind: 'rank', from: prevRank, to: rank })
  if (prevStatus !== status) out.push({ kind: 'status', from: prevStatus, to: status })
  if (prev.position !== next.position) out.push({ kind: 'position', to: next.position })
  if (prev.invalidation.price !== next.invalidation.price)
    out.push({ kind: 'invalidation', from: prev.invalidation.price, to: next.invalidation.price })
  if (!sameTargets(prev, next)) out.push({ kind: 'targets' })
  if (Math.abs(next.relative_confidence - prev.relative_confidence) >= LIKELIHOOD_STEP)
    out.push({
      kind: 'likelihood',
      from: prev.relative_confidence,
      to: next.relative_confidence,
    })
  return out
}

const time = (iso: string) => {
  const t = Date.parse(iso)
  return Number.isNaN(t) ? 0 : t
}

/** Snapshot changes and the events that matter, newest first. */
export function buildTimeline(detail: ScenarioDetail): TimelineEntry[] {
  const entries: { entry: TimelineEntry; order: number }[] = []
  let prev: Scenario | null = null
  for (const snap of detail.history) {
    // When older snapshots were cut off, the first one shown is only the baseline.
    const baseline = prev === null && detail.history_has_more
    const changes = baseline ? [] : changesBetween(prev, snap)
    prev = snap
    if (changes.length > 0)
      entries.push({ entry: { kind: 'snapshot', at: snap.as_of, changes }, order: 0 })
  }
  for (const event of detail.events) {
    // Created and rescored are covered by the snapshot changes.
    if (event.type === 'created' || event.type === 'rescored') continue
    entries.push({ entry: { kind: 'event', at: event.ts, event }, order: 1 })
  }
  // Leaving the top 20 writes no snapshot or event; the head says when it happened.
  const left = detail.scenario.left_as_of
  if (left && detail.scenario.current === false)
    entries.push({ entry: { kind: 'left', at: left }, order: 1 })
  // Stable sort: newest first; at the same time an event comes before its snapshot (the list is
  // read downwards in time order reversed, so the later cause reads first).
  return entries
    .map((e, i) => ({ ...e, i }))
    .sort((a, b) => time(b.entry.at) - time(a.entry.at) || b.order - a.order || a.i - b.i)
    .map((e) => e.entry)
}

const rankText = (r: number | null) => (r === null ? 'out of the top 20' : `rank ${r}`)

export function describeChange(c: Change, degree: Degree, decimals: number): string {
  switch (c.kind) {
    case 'created':
      return c.rank === null ? 'Found' : `Found at ${rankText(c.rank)}`
    case 'rank':
      return `Moved from ${rankText(c.from)} to ${rankText(c.to)}`
    case 'status':
      return `Status changed from ${statusLabel(c.from)} to ${statusLabel(c.to)}`
    case 'position':
      return capitalize(formatWaveRefs(c.to, degree))
    case 'invalidation':
      return `Invalid level moved from ${levelText(c.from, decimals)} to ${levelText(c.to, decimals)}`
    case 'targets':
      return 'Targets changed'
    case 'likelihood':
      return `Share of the ranking ${c.to > c.from ? 'rose' : 'fell'} from ${likelihoodText(c.from)} to ${likelihoodText(c.to)}`
  }
}

const num = (v: unknown): number | null => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const str = (v: unknown): string | null => (typeof v === 'string' && v !== '' ? v : null)

/** A sentence for an event, or null for the ones the snapshot changes already cover. */
export function describeScenarioEvent(
  e: ScenarioEvent,
  degree: Degree,
  decimals: number,
  side: Side,
): string | null {
  const p = e.payload
  const inWords = (rule: string) => capitalize(formatWaveRefs(ruleWords(rule, side), degree))
  switch (e.type) {
    case 'target_hit': {
      const low = num(p.low)
      const high = num(p.high)
      const basis = Array.isArray(p.basis) ? str(p.basis[0]) : null
      const zone =
        low !== null && high !== null
          ? `${formatPrice(low, decimals)}–${formatPrice(high, decimals)}`
          : null
      const parts = [zone, basis ? basisWords(basis, degree) : null].filter(Boolean)
      return parts.length > 0 ? `Target reached: ${parts.join(', ')}` : 'Target reached'
    }
    case 'invalidated': {
      const price = num(p.price)
      const rule = str(p.rule)
      const trigger =
        p.trigger === 'close_beyond' || p.trigger === 'trade_through' ? p.trigger : null
      const at = price !== null ? ` at ${formatPrice(price, decimals)}` : ''
      const how = trigger ? ` (${triggerWord(trigger)})` : ''
      return `Invalidated${at}${how}${rule ? `. ${inWords(rule)}` : ''}`
    }
    case 'completed':
      return 'Completed'
    case 'superseded': {
      const price = num(p.price)
      const at = price !== null ? ` at ${formatPrice(price, decimals)}` : ''
      if (p.reason === 'wave_extended') {
        const rule = str(p.rule)
        return rule ? `Replaced${at}. ${inWords(rule)}` : `Replaced${at} by a longer count`
      }
      if (p.reason === 'wick') return `Replaced${at} (wick through the level)`
      return `Replaced${at}`
    }
    case 'created':
    case 'rescored':
      return null
  }
}

/** The count that replaced this one, from a `superseded` event (wave_extended or wick). */
export function successorOf(e: ScenarioEvent): string | null {
  return e.type === 'superseded' ? str(e.payload.by) : null
}
