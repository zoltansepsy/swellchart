import { render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TF_SECONDS } from '@/features/chart/candles'
import { ChartContext } from '@/features/chart/overlays/context'
import { ReplayFollow } from '@/features/mtf/replay/ReplayFollow'
import { fixtureBars } from '@/test/candles'
import { realChart, stubCanvas } from '@/test/realChart'

beforeEach(() => {
  stubCanvas()
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const bars = fixtureBars({ count: 300, tf: '1h' })
const step = TF_SECONDS['1h']

function mount(rebased: unknown) {
  const chart = realChart('1h', bars.slice(0, 200))
  const scroll = vi.spyOn(chart.controller.chart.timeScale(), 'scrollToPosition')
  const view = render(
    <ChartContext.Provider value={chart.context}>
      <ReplayFollow rebased={rebased} />
    </ChartContext.Provider>,
  )
  return { chart, scroll, view }
}

describe('ReplayFollow on the real library', () => {
  it('scrolls to the newest bar after the chart was rebuilt', () => {
    const first = bars.slice(0, 200)
    const { chart, scroll, view } = mount(first)
    scroll.mockClear()
    const next = bars.slice(0, 150)
    view.rerender(
      <ChartContext.Provider value={chart.context}>
        <ReplayFollow rebased={next} />
      </ChartContext.Provider>,
    )
    chart.controller.setData('k', next, [])
    expect(scroll).toHaveBeenCalled()
    chart.destroy()
  })

  it('follows a step forward when the view is at the right edge', () => {
    const history = bars.slice(0, 200)
    const { chart, scroll } = mount(history)
    scroll.mockClear()
    chart.controller.setData('k', history, [bars[200]!])
    expect(scroll).toHaveBeenCalled()
    chart.destroy()
  })

  it('leaves a view the user scrolled back alone', () => {
    const history = bars.slice(0, 200)
    const { chart, scroll } = mount(history)
    // The first event after mount is the rebuild; settle it, then scroll back.
    chart.controller.setData('k', history, [bars[200]!])
    scroll.mockClear()
    vi.spyOn(chart.controller.chart.timeScale(), 'scrollPosition').mockReturnValue(-60)
    chart.controller.setData('k', history, [bars[200]!, bars[201]!])
    expect(scroll).not.toHaveBeenCalled()
    void step
    chart.destroy()
  })
})
