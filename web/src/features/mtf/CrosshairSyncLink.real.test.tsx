import { render } from '@testing-library/react'
import type { MouseEventParams } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartContext } from '@/features/chart/overlays/context'
import { CrosshairSyncLink } from '@/features/mtf/CrosshairSyncLink'
import { CrosshairHubContext, createCrosshairHub } from '@/features/mtf/crosshairSync'
import { fixtureBars } from '@/test/candles'
import { realChart, stubCanvas } from '@/test/realChart'

// Two real charts (1h and 4h) on one hub, in jsdom.
let frames: FrameRequestCallback[] = []
const runFrames = () => {
  const run = frames
  frames = []
  run.forEach((f) => f(0))
}

beforeEach(() => {
  stubCanvas()
  frames = []
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => frames.push(cb))
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('CrosshairSyncLink on real charts', () => {
  it('puts the other chart on the bar that contains the moved one, and does not echo', () => {
    const hourly = realChart('1h', fixtureBars({ count: 800, tf: '1h' }))
    const fourHour = realChart('4h', fixtureBars({ count: 200, tf: '4h' }))
    const hub = createCrosshairHub()
    render(
      <CrosshairHubContext.Provider value={hub}>
        <ChartContext.Provider value={hourly.context}>
          <CrosshairSyncLink id="1h" />
        </ChartContext.Provider>
        <ChartContext.Provider value={fourHour.context}>
          <CrosshairSyncLink id="4h" />
        </ChartContext.Provider>
      </CrosshairHubContext.Provider>,
    )
    const echoes = vi.fn()
    hourly.controller.subscribeUserCursor(echoes)

    const bars = fixtureBars({ count: 800, tf: '1h' })
    const index = bars.length - 10
    const fire = (
      hourly.controller as unknown as { onCrosshair: (p: Partial<MouseEventParams>) => void }
    ).onCrosshair
    fire({
      logical: index as MouseEventParams['logical'],
      point: { x: 10, y: 10 } as MouseEventParams['point'],
      paneIndex: 0,
      sourceEvent: {} as MouseEventParams['sourceEvent'],
    })
    runFrames()

    const hourBar = bars[index]!
    const shown = fourHour.store.getState().crosshair
    expect(shown).not.toBeNull()
    const fourHourSeconds = 4 * 3600
    expect(shown!.bar.time).toBe(Math.floor(hourBar.time / fourHourSeconds) * fourHourSeconds)
    // The 4h chart following does not publish: the 1h chart's own listener fired once, for the
    // user's move, and nothing came back.
    expect(echoes).toHaveBeenCalledTimes(1)
    expect(hourly.store.getState().crosshair?.bar.time).toBe(hourBar.time)

    hourly.destroy()
    fourHour.destroy()
  })

  it('clears the follower when the pointer leaves', () => {
    const hourly = realChart('1h', fixtureBars({ count: 800, tf: '1h' }))
    const fourHour = realChart('4h', fixtureBars({ count: 200, tf: '4h' }))
    const hub = createCrosshairHub()
    render(
      <CrosshairHubContext.Provider value={hub}>
        <ChartContext.Provider value={hourly.context}>
          <CrosshairSyncLink id="1h" />
        </ChartContext.Provider>
        <ChartContext.Provider value={fourHour.context}>
          <CrosshairSyncLink id="4h" />
        </ChartContext.Provider>
      </CrosshairHubContext.Provider>,
    )
    const fire = (hourly.controller as unknown as { onCrosshair: (p: object) => void }).onCrosshair
    fire({
      logical: 790,
      point: { x: 10, y: 10 },
      paneIndex: 0,
      sourceEvent: {},
    })
    runFrames()
    expect(fourHour.store.getState().crosshair).not.toBeNull()
    fire({})
    runFrames()
    expect(fourHour.store.getState().crosshair).toBeNull()
    hourly.destroy()
    fourHour.destroy()
  })

  it('stops following after it unmounts', () => {
    const chart = realChart('1h', fixtureBars({ count: 100, tf: '1h' }))
    const hub = createCrosshairHub()
    const view = render(
      <CrosshairHubContext.Provider value={hub}>
        <ChartContext.Provider value={chart.context}>
          <CrosshairSyncLink id="1h" />
        </ChartContext.Provider>
      </CrosshairHubContext.Provider>,
    )
    view.unmount()
    hub.publish({ source: '4h', time: fixtureBars({ count: 100, tf: '1h' })[90]!.time, price: 5 })
    expect(chart.store.getState().crosshair).toBeNull()
    chart.destroy()
  })
})
