import type { LinePoint, Plan } from '@/lib/plans'

/** A plan whose entry follows a line: what its levels are around the bar shown. */
export interface LineView {
  first: LinePoint
  /** The open of the bar `entry.price` is for. */
  at: string
  /** The level of the bar after it, when the order can still wait in one. */
  next: LinePoint | null
  /** The order is still waiting, so it has to move at every bar close. */
  moving: boolean
}

export function lineView(plan: Plan): LineView | null {
  const line = plan.entry.line
  const first = line?.levels[0]
  if (!line || !first) return null
  const at = Date.parse(line.at)
  return {
    first,
    at: line.at,
    next: line.levels.find((l) => Date.parse(l.at) > at) ?? null,
    moving: plan.status === 'proposed',
  }
}
