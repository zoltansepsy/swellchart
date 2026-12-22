import { render } from '@testing-library/react'
import { useState } from 'react'
import { describe, expect, it } from 'vitest'

import type { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { useReadoutSlot } from '@/features/chart/overlays/hooks'
import { createRegistry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'

function Gap({ price }: { price: number }) {
  useReadoutSlot('gap', () => ({ price }))
  return null
}

function Harness({
  readoutSlots,
}: {
  readoutSlots: ReturnType<typeof createRegistry<string, ReadoutEntry>>
}) {
  const [showFvg, setShowFvg] = useState(true)
  const value = { controller: {} as ChartController, readoutSlots } as unknown as ChartContextValue
  return (
    <ChartContext.Provider value={value}>
      <Gap price={1} />
      {showFvg && <Gap price={2} />}
      <button onClick={() => setShowFvg(false)}>hide</button>
    </ChartContext.Provider>
  )
}

describe('useReadoutSlot', () => {
  it('keeps providers per owner: unmounting removes only its own', () => {
    const readoutSlots = createRegistry<string, ReadoutEntry>()
    const { getByText } = render(<Harness readoutSlots={readoutSlots} />)
    expect(readoutSlots.getSnapshot().size).toBe(2)
    getByText('hide').click()
    // Re-render happens synchronously enough for the effect cleanup to have run.
    return Promise.resolve().then(() => {
      const left = [...readoutSlots.getSnapshot().values()]
      expect(left).toHaveLength(1)
      expect(left[0]!.provider(0)?.price).toBe(1)
    })
  })
})
