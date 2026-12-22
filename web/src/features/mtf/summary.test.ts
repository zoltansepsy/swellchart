import { describe, expect, it } from 'vitest'

import { cellScenarios, summaryKeys, usableAt } from '@/features/mtf/summary'
import { queryKeys } from '@/lib/queryKeys'
import { mtfSummary } from '@/test/mtfFixtures'

const summary = mtfSummary({ conflicts: 3 })

describe('usableAt', () => {
  it('gives the live summary only to the live view', () => {
    const live = { asOf: null, summary }
    expect(usableAt(live, null)).toBe(summary)
    expect(usableAt(live, 1000)).toBeNull()
  })

  it('gives an as-of summary only when it was asked for a time at or before the replay time', () => {
    const asked = { asOf: 1000, summary }
    expect(usableAt(asked, 1000)).toBe(summary)
    expect(usableAt(asked, 5000)).toBe(summary)
    // Scrubbing backward: the later summary kept by keepPreviousData is not drawn.
    expect(usableAt(asked, 999)).toBeNull()
    expect(usableAt(asked, null)).toBeNull()
  })

  it('has nothing without a result', () => {
    expect(usableAt(undefined, null)).toBeNull()
    expect(usableAt(undefined, 10)).toBeNull()
  })
})

describe('summaryKeys', () => {
  it('keeps live and replay keys apart, replay under its own root', () => {
    const live = summaryKeys.live('X', null, '1d')
    const replay = summaryKeys.asOf('X', 100, null, '1d')
    expect(live).not.toEqual(replay)
    expect(live.slice(0, 1)).toEqual(queryKeys.analysis)
    expect(replay[0]).toBe('replay')
    expect(summaryKeys.asOf('X', 100, null, '1d')).not.toEqual(
      summaryKeys.asOf('X', 160, null, '1d'),
    )
  })
})

describe('cellScenarios', () => {
  it('highlights the selected count when it is in the timeframe top five', () => {
    const cell = cellScenarios(summary, '4h', 'scn-4h-2')!
    expect(cell.highlighted?.scenario_id).toBe('scn-4h-2')
    expect(cell.shown).toHaveLength(5)
    expect(cell.inTree).toBe(true)
  })

  it("highlights the focus tree's count on a timeframe where nothing is selected", () => {
    const focused = mtfSummary({ focus: 'scn-4h-2' })
    expect(cellScenarios(focused, '1h', 'scn-4h-2')!.highlighted?.scenario_id).toBe('scn-1h-1')
    expect(cellScenarios(focused, '1d', 'scn-4h-2')!.highlighted?.scenario_id).toBe('scn-1d-2')
  })

  it('has no highlight and says so when the timeframe is not in the tree', () => {
    const focused = mtfSummary({ focus: 'scn-4h-2' })
    const cell = cellScenarios(focused, '1w', 'scn-4h-2')!
    expect(cell.highlighted).toBeNull()
    expect(cell.inTree).toBe(false)
    expect(cell.shown).toHaveLength(5)
  })

  it('appends the highlighted count when it ranks below the top five', () => {
    const base = mtfSummary()
    const eighth = { ...base.timeframes[2]!.scenarios[0]!, scenario_id: 'scn-4h-8', rank: 8 }
    const tree = { ...base, focus: { ...base.focus!, scenarios: [eighth] } }
    const cell = cellScenarios(tree, '4h', null)!
    expect(cell.highlighted?.scenario_id).toBe('scn-4h-8')
    expect(cell.shown.at(-1)?.scenario_id).toBe('scn-4h-8')
    expect(cell.shown).toHaveLength(6)
    expect(cell.total).toBe(8)
  })

  it('returns null for a timeframe that is not analysed', () => {
    expect(cellScenarios(mtfSummary({ analysed: false }), '4h', null)).toBeNull()
  })

  it('filters the conflicts to the timeframe and carries its next move', () => {
    const four = cellScenarios(summary, '4h', null)!
    expect(four.conflicts.map((c) => c.lower_timeframe)).toEqual(['1h', '4h'])
    expect(four.nextMove).toBe(summary.timeframes.find((t) => t.timeframe === '4h')!.next_move)
    expect(cellScenarios(summary, '1w', null)!.conflicts).toEqual([])
  })
})
