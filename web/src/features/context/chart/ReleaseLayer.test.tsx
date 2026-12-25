import { render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartContext } from '@/features/chart/overlays/context'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { ReleasePrimitive } from '@/features/context/chart/ReleasePrimitive'
import type { Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { realChart, stubCanvas } from '@/test/realChart'
import { roadMapBars } from '@/test/roadMapFixtures'

let cleanup = () => {}

beforeEach(() => {
  resetStores()
  stubCanvas()
})
afterEach(() => {
  cleanup()
  cleanup = () => {}
  vi.restoreAllMocks()
})

function mount(tf: Timeframe, failed = false) {
  const chart = realChart(tf, roadMapBars(tf, 100))
  chart.store.setState({ ready: true })
  const draw = vi.spyOn(ReleasePrimitive.prototype, 'setMarks')
  const view = render(
    <Providers
      seed={
        failed
          ? (c) => {
              c.removeQueries({ queryKey: queryKeys.releases })
              c.setQueryDefaults(queryKeys.releases, { queryFn: () => Promise.reject(new Error()) })
            }
          : undefined
      }
    >
      <ChartContext.Provider value={chart.context}>
        <ReleaseLayer />
      </ChartContext.Provider>
    </Providers>,
  )
  cleanup = () => {
    view.unmount()
    chart.destroy()
  }
  return { draw, lines: () => chart.context.summaryLines.getSnapshot() }
}

describe('ReleaseLayer', () => {
  it('marks the releases on 1h and says the next one', () => {
    const { draw, lines } = mount('1h')
    expect(draw.mock.lastCall?.[0]).toHaveLength(6)
    expect(lines().get('releases')).toMatch(/^Next release: US jobs report, /)
  })

  it('draws nothing on 1w', () => {
    expect(mount('1w').draw).not.toHaveBeenCalled()
  })

  it('draws nothing when the calendar cannot be read', () => {
    const { draw, lines } = mount('1h', true)
    expect(draw.mock.lastCall?.[0]).toEqual([])
    expect(lines().has('releases')).toBe(false)
  })
})
