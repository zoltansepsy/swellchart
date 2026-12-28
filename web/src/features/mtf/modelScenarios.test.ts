import { describe, expect, it } from 'vitest'

import { modelScenarios } from '@/features/mtf/modelScenarios'
import type { CellCounts } from '@/features/mtf/summary'
import type { MtfModel } from '@/features/mtf/useMtfModel'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const all = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })
const model = { status: 'success', retry: () => {} } as unknown as MtfModel

describe('modelScenarios', () => {
  it('gives a chosen count below the fifth its own chip', () => {
    const sixth = { ...all[0]!, scenario_id: 'sixth', rank: 6 }
    const shown = [...all.slice(0, 5), sixth]
    const counts = { shown, highlighted: sixth } as CellCounts
    expect(modelScenarios(model, counts).extra).toBe(sixth)
    expect(modelScenarios(model, { ...counts, highlighted: all[0]! }).extra).toBeNull()
  })
})
