import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createStore } from 'zustand/vanilla'

import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { WholeCountLayer } from '@/features/scenarios/chart/WholeCountLayer'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

const all = fixtureBars({ count: 3000, tf: '1d' })
const base = fixtureScenarios({ bars: all, tf: '1d' })[0]!
/** A count that starts at bar `i` of `all`, between the two prices. */
const countFrom = (i: number, low = 90_000, high = 100_000) => ({
  ...base,
  waves: [
    {
      ...base.waves[0]!,
      start: { ts: new Date(all[i]!.time * 1000).toISOString(), price: low },
      end: { ts: new Date(all[i + 10]!.time * 1000).toISOString(), price: high },
    },
  ],
})

const host = document.createElement('div')
host.dataset.chartReady = 'true'
const canvas = document.createElement('div')
host.append(canvas)

let loaded = all.slice(-1000)
const store = createStore(() => ({
  ready: true,
  dataKey: `${base.instrument}|1d`,
  latest: {},
  stats: { firstTime: loaded[0]!.time },
}))
const controller = {
  get loadedBars() {
    return loaded
  },
  canLoadOlder: true,
  plotWidth: 1100,
  barSpacing: 7,
  timeToLogical: (t: number) => (t - loaded[0]!.time) / 86_400,
  loadOlderBars: vi.fn(),
  showSpan: vi.fn(),
  showLatest: vi.fn(),
  labels: { setReserved: vi.fn(), room: 0 },
}
const chart = {
  chartElement: () => canvas,
  timeScale: () => ({ subscribeSizeChange() {}, unsubscribeSizeChange() {} }),
}
vi.mock('@/features/chart/overlays/hooks', () => ({
  useChart: () => ({ chart, controller, store, timeframe: '1d' }),
}))

const frame = () => act(() => new Promise<void>((r) => requestAnimationFrame(() => r())))
const olderPage = async () => {
  loaded = all
  act(() => store.setState({ stats: { firstTime: loaded[0]!.time } }))
  await frame()
}
const ask = async (scenario = countFrom(2500)) => {
  act(() => useWholeCount.getState().show(scenario))
  await frame()
}

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: base.instrument, timeframe: '1d' })
  useWholeCount.getState().clear()
  loaded = all.slice(-1000)
  controller.canLoadOlder = true
  vi.clearAllMocks()
  document.body.append(host)
})
afterEach(() => host.remove())

function Layer({ olderFailed = false, hasOlder = true }) {
  return <WholeCountLayer olderFailed={olderFailed} hasOlder={hasOlder} loadingOlder={false} />
}

describe('WholeCountLayer', () => {
  it('stops waiting when the last page brings no bars', async () => {
    const view = render(<Layer />)
    await ask(countFrom(100))
    controller.canLoadOlder = false
    view.rerender(<Layer hasOlder={false} />)
    await frame()
    expect(screen.getByRole('status')).toHaveTextContent('The count starts before what fits here')
  })

  it('shows a count that is loaded, says so and goes back to the former zoom', async () => {
    render(<Layer />)
    await ask()
    const [from, to] = controller.showSpan.mock.lastCall!
    expect(from).toBeLessThan(500)
    expect(to).toBeGreaterThan(999)
    expect(screen.getByRole('status')).toHaveTextContent('The whole count')
    await userEvent.click(screen.getByRole('button', { name: 'Back to the newest bars' }))
    expect(controller.showLatest).toHaveBeenCalledWith(7)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('acts again when the same count is asked for again', async () => {
    render(<Layer />)
    await ask()
    await ask()
    expect(controller.showSpan).toHaveBeenCalledTimes(2)
  })

  it('loads older pages first and says so', async () => {
    render(<Layer />)
    await ask(countFrom(100))
    expect(controller.loadOlderBars).toHaveBeenCalled()
    expect(controller.showSpan).not.toHaveBeenCalled()
    expect(screen.getByRole('status')).toHaveTextContent(
      'Loading older prices to show the whole count',
    )
    await olderPage()
    expect(controller.showSpan.mock.lastCall![0]).toBeLessThan(100)
    expect(screen.getByRole('status')).toHaveTextContent('The whole count')
  })

  it('leaves the line of the failed page to the chart', async () => {
    const view = render(<Layer />)
    await ask(countFrom(100))
    view.rerender(<Layer olderFailed />)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('gives up when the user moves the chart while older prices load', async () => {
    render(<Layer />)
    await ask(countFrom(100))
    act(() => void canvas.dispatchEvent(new Event('wheel')))
    await olderPage()
    expect(controller.showSpan).not.toHaveBeenCalled()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('drops the request when another market is chosen', async () => {
    render(<Layer />)
    await ask()
    act(() => useUi.setState({ instrument: 'ETHUSDT@binance-spot' }))
    expect(useWholeCount.getState().request).toBeNull()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('waits for the chart to hold the count’s bars', async () => {
    act(() => store.setState({ ready: false }))
    render(<Layer />)
    await ask()
    expect(controller.showSpan).not.toHaveBeenCalled()
    act(() => store.setState({ ready: true }))
    await frame()
    expect(controller.showSpan).toHaveBeenCalled()
  })

  it('turns the log scale on for a long rise, says so and undoes it', async () => {
    render(<Layer />)
    await ask(countFrom(2500, 200, 100_000))
    expect(useWholeCount.getState().logScale).toBe(true)
    expect(useUi.getState().logScale).toBe(false)
    expect(screen.getByRole('status')).toHaveTextContent('on a log scale')
    await userEvent.click(screen.getByRole('button', { name: 'Use the normal scale' }))
    expect(useWholeCount.getState().logScale).toBe(false)
  })

  it('leaves the user’s own log scale alone', async () => {
    useUi.setState({ logScale: true })
    render(<Layer />)
    await ask(countFrom(2500, 200, 100_000))
    expect(useWholeCount.getState().logScale).toBe(false)
  })

  it('says when the count starts before what can be shown', async () => {
    controller.canLoadOlder = false
    render(<Layer />)
    await ask(countFrom(100))
    expect(screen.getByRole('status')).toHaveTextContent('The count starts before what fits here')
  })

  it('does not carry out a shown request again when the screen comes back', async () => {
    const view = render(<Layer />)
    await ask()
    view.unmount()
    expect(useWholeCount.getState().request).toBeNull()
  })
})
