import { describe, expect, it } from 'vitest'

import { fixtureDetail } from '@/test/scenarioFixtures'
import { nextMove, treeRows } from '@/features/scenarios/tree'
import { mtfScenarios } from '@/test/mtfFixtures'

const all = mtfScenarios()
const scenario = all['4h'][0]!

describe('nextMove', () => {
  it('follows the wave in progress: an odd wave goes with the count, an even wave against it', () => {
    const odd = { ...scenario, direction: 'up' as const, waves: [done(), done(), open()] }
    expect(nextMove(odd)).toBe('up')
    const even = { ...scenario, direction: 'up' as const, waves: [done(), open()] }
    expect(nextMove(even)).toBe('down')
    expect(nextMove({ ...even, direction: 'down' })).toBe('up')
  })

  it('is the opposite of a complete count', () => {
    const complete = { ...scenario, direction: 'up' as const, waves: [done(), done(), done()] }
    expect(nextMove(complete)).toBe('down')
    expect(nextMove({ ...complete, direction: 'down' })).toBe('up')
  })
})

function done() {
  return { ...scenario.waves[0]!, confirmed: true }
}
function open() {
  return { ...scenario.waves[0]!, confirmed: false }
}

describe('treeRows', () => {
  it('lists ancestors root first, then the count, then its children, with depths', () => {
    const detail = {
      ...fixtureDetail(scenario),
      tree: { ancestors: [all['1w'][0]!, all['1d'][0]!], children: [all['1h'][1]!], score: 0.6 },
    }
    const { rows, hiddenChildren } = treeRows(detail)
    expect(rows.map((r) => [r.scenario.timeframe, r.depth, r.role])).toEqual([
      ['1w', 0, 'ancestor'],
      ['1d', 1, 'ancestor'],
      ['4h', 2, 'self'],
      ['1h', 3, 'child'],
    ])
    expect(hiddenChildren).toBe(0)
  })

  it('shows at most eight children and says how many are left out', () => {
    const kids = Array.from({ length: 11 }, (_, i) => ({
      ...all['1h'][0]!,
      scenario_id: `k${i}`,
    }))
    const { rows, hiddenChildren } = treeRows({
      ...fixtureDetail(scenario),
      tree: { ancestors: [], children: kids, score: 0.5 },
    })
    expect(rows.filter((r) => r.role === 'child')).toHaveLength(8)
    expect(hiddenChildren).toBe(3)
  })

  it('has only the count when there is no tree', () => {
    const { rows } = treeRows(fixtureDetail(scenario))
    expect(rows.map((r) => r.role)).toEqual(['self'])
  })
})
