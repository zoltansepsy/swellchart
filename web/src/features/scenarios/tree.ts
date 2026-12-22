import { inProgressIndex } from '@/features/scenarios/format'
import type { ScenarioDetail } from '@/features/scenarios/api'
import type { Direction, Scenario } from '@/lib/contract'

/**
 * The direction price is expected to move next, as the backend reads it (waves/trees.py
 * `next_move`): a count in progress goes the way of its wave in progress (odd waves with the
 * count, even waves against it); a complete count is followed by the opposite of its direction.
 */
export function nextMove(s: Scenario): Direction {
  const index = inProgressIndex(s)
  const opposite: Direction = s.direction === 'up' ? 'down' : 'up'
  if (index === -1) return opposite
  return (index + 1) % 2 === 1 ? s.direction : opposite
}

export interface TreeRow {
  scenario: Scenario
  depth: number
  role: 'ancestor' | 'self' | 'child'
}

export const MAX_CHILD_ROWS = 8

/** Ancestors (root first), the count, then its children (by timeframe and rank). */
export function treeRows(detail: ScenarioDetail): { rows: TreeRow[]; hiddenChildren: number } {
  const tree = detail.tree
  const ancestors = tree?.ancestors ?? []
  const children = tree?.children ?? []
  const rows: TreeRow[] = ancestors.map((scenario, depth) => ({
    scenario,
    depth,
    role: 'ancestor',
  }))
  rows.push({ scenario: detail.scenario, depth: ancestors.length, role: 'self' })
  for (const scenario of children.slice(0, MAX_CHILD_ROWS)) {
    rows.push({ scenario, depth: ancestors.length + 1, role: 'child' })
  }
  return { rows, hiddenChildren: Math.max(0, children.length - MAX_CHILD_ROWS) }
}
