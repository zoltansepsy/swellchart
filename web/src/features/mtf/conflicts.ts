import type { Conflict } from '@/lib/analysis'
import type { Timeframe } from '@/lib/contract'

/** The conflicts a timeframe is on either side of. */
export function conflictsFor(conflicts: readonly Conflict[], tf: Timeframe): Conflict[] {
  return conflicts.filter((c) => c.higher_timeframe === tf || c.lower_timeframe === tf)
}

/** The timeframe on the other side of the conflict. */
export function otherSide(c: Conflict, tf: Timeframe): Timeframe {
  return c.higher_timeframe === tf ? c.lower_timeframe : c.higher_timeframe
}

/** "1h expects up; 4h expects down", the timeframe asked about first. */
export function conflictLabel(c: Conflict, tf: Timeframe): string {
  const mine = c.higher_timeframe === tf ? c.higher_move : c.lower_move
  const theirs = c.higher_timeframe === tf ? c.lower_move : c.higher_move
  return `${tf} expects ${mine}; ${otherSide(c, tf)} expects ${theirs}`
}

export function timeframesInConflict(conflicts: readonly Conflict[]): Set<Timeframe> {
  const out = new Set<Timeframe>()
  for (const c of conflicts) {
    out.add(c.higher_timeframe)
    out.add(c.lower_timeframe)
  }
  return out
}

/** "1d, 4h" or "1d and 4h": the timeframes a timeframe conflicts with, for labels. */
export function conflictPartners(conflicts: readonly Conflict[], tf: Timeframe): Timeframe[] {
  return conflictsFor(conflicts, tf).map((c) => otherSide(c, tf))
}
