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
  setFooterTop: vi.fn(),
  labels: {
    setReserved: vi.fn(),
    room: 0,
    onRoom: (listener: () => void) => {
      roomHeard = listener
      return () => {}
    },
  },
}
let roomHeard = () => {}
let ranged = () => {}
let visibleRange = { from: -10_000, to: 10_000 }
const chart = {
  chartElement: () => canvas,
  timeScale: () => ({
    subscribeSizeChange() {},
    unsubscribeSizeChange() {},
    subscribeVisibleLogicalRangeChange: (listener: () => void) => {
      ranged = listener
    },
    unsubscribeVisibleLogicalRangeChange() {},
    getVisibleLogicalRange: () => visibleRange,
  }),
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
  controller.plotWidth = 1100
  visibleRange = { from: -10_000, to: 10_000 }
  vi.clearAllMocks()
  document.body.append(host)
})
afterEach(() => host.remove())

type Counts = Parameters<typeof WholeCountLayer>[0]['counts']
/** The counts as the chart draws them: the one asked for is highlighted, unless said. */
function Layer({
  olderFailed = false,
  hasOlder = true,
  loadingOlder = false,
  counts,
}: {
  olderFailed?: boolean
  hasOlder?: boolean
  loadingOlder?: boolean
  counts?: Counts
}) {
  const asked = useWholeCount((s) => s.request?.scenario)
  return (
    <WholeCountLayer
      counts={
        counts !== undefined
          ? counts
          : { status: 'success', all: asked ? [asked] : [], highlighted: asked ?? null }
      }
      olderFailed={olderFailed}
      hasOlder={hasOlder}
      loadingOlder={loadingOlder}
    />
  )
}
const line = () => screen.getByRole('status')

describe('WholeCountLayer', () => {
  it('stops waiting when the last page brings no bars', async () => {
    const view = render(<Layer />)
    await ask(countFrom(100))
    controller.canLoadOlder = false
    view.rerender(<Layer hasOlder={false} />)
    await frame()
    expect(line()).toHaveTextContent('The count starts before what fits here')
  })

  it('shows a count that is loaded, says so and goes back to the former zoom', async () => {
    render(<Layer />)
    await ask()
    const [from, to] = controller.showSpan.mock.lastCall!
    expect(from).toBeLessThan(500)
    expect(to).toBeGreaterThan(999)
    expect(line()).toHaveTextContent('The whole count')
    await userEvent.click(screen.getByRole('button', { name: 'Back to the newest bars' }))
    expect(controller.showLatest).toHaveBeenCalledWith(7)
    expect(line()).toBeEmptyDOMElement()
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
    expect(line()).toHaveTextContent('Loading older prices to show the whole count')
    await olderPage()
    expect(controller.showSpan.mock.lastCall![0]).toBeLessThan(100)
    expect(line()).toHaveTextContent('The whole count')
  })

  it('leaves the line of the failed page to the chart', async () => {
    const view = render(<Layer />)
    await ask(countFrom(100))
    view.rerender(<Layer olderFailed />)
    expect(line()).toBeEmptyDOMElement()
  })

  it('gives up when the user moves the chart while older prices load', async () => {
    render(<Layer />)
    await ask(countFrom(100))
    act(() => void canvas.dispatchEvent(new Event('wheel')))
    await olderPage()
    expect(controller.showSpan).not.toHaveBeenCalled()
    expect(line()).toBeEmptyDOMElement()
  })

  it('drops the request when another market is chosen', async () => {
    render(<Layer />)
    await ask()
    act(() => useUi.setState({ instrument: 'ETHUSDT@binance-spot' }))
    expect(useWholeCount.getState().request).toBeNull()
    expect(line()).toBeEmptyDOMElement()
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
    expect(line()).toHaveTextContent('on a log scale')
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
    expect(line()).toHaveTextContent('The count starts before what fits here')
  })

  it('does not carry out a shown request again when the screen comes back', async () => {
    const view = render(<Layer />)
    await ask()
    view.unmount()
    expect(useWholeCount.getState().request).toBeNull()
  })

  it('keeps one empty status element from the start, for a screen reader', () => {
    render(<Layer />)
    expect(line()).toBeEmptyDOMElement()
  })

  it('does not ask for a failed page again until "Try again" has succeeded', async () => {
    const view = render(<Layer />)
    await ask(countFrom(100))
    expect(controller.loadOlderBars).toHaveBeenCalledTimes(1)
    for (let i = 0; i < 3; i++) {
      view.rerender(<Layer loadingOlder />)
      view.rerender(<Layer olderFailed />)
      await frame()
    }
    expect(controller.loadOlderBars).toHaveBeenCalledTimes(1)
    view.rerender(<Layer loadingOlder />)
    await frame()
    await olderPage()
    view.rerender(<Layer />)
    await frame()
    expect(line()).toHaveTextContent('The whole count')
  })

  it('fits again when the price labels take another room, until the user moves', async () => {
    render(<Layer />)
    await ask()
    act(() => roomHeard())
    await frame()
    expect(controller.showSpan).toHaveBeenCalledTimes(2)
    act(() => void canvas.dispatchEvent(new Event('wheel')))
    act(() => roomHeard())
    await frame()
    expect(controller.showSpan).toHaveBeenCalledTimes(2)
  })

  it('stops saying "whole" once the count has left the view, and offers it again', async () => {
    render(<Layer />)
    await ask()
    visibleRange = { from: 900, to: 1010 }
    act(() => ranged())
    expect(line()).toHaveTextContent('Not all of the count is in view')
    await userEvent.click(screen.getByRole('button', { name: 'Whole count' }))
    await frame()
    expect(controller.showSpan).toHaveBeenCalledTimes(2)
  })

  it('says what is drawn instead of the count asked for', async () => {
    const other = { ...countFrom(2600), scenario_id: 'other' }
    const view = render(<Layer />)
    await ask()
    const asked = useWholeCount.getState().request!.scenario
    const show = (counts: Counts) => view.rerender(<Layer counts={counts} />)
    show({ status: 'success', all: [asked, other], highlighted: other })
    expect(line()).toHaveTextContent('Another count is picked')
    show({ status: 'success', all: [other], highlighted: other })
    expect(line()).toHaveTextContent('That count is gone')
    expect(screen.getByRole('button', { name: 'Whole count' })).toBeInTheDocument()
    show({ status: 'error', all: [], highlighted: null })
    expect(line()).toHaveTextContent('Wave counts could not be loaded')
    show(null)
    expect(line()).toHaveTextContent('Wave counts are switched off')
  })

  it('ends in the normal scale although the user switched their own log scale on', async () => {
    render(<Layer />)
    await ask(countFrom(2500, 200, 100_000))
    act(() => useUi.getState().toggleLogScale())
    await userEvent.click(screen.getByRole('button', { name: 'Use the normal scale' }))
    expect(useUi.getState().logScale).toBe(false)
    expect(useWholeCount.getState().logScale).toBe(false)
  })

  it('loads no further once the count cannot fit, and says so', async () => {
    controller.plotWidth = 20 // Room for under 700 bars, and 1,000 are loaded.
    render(<Layer />)
    await ask(countFrom(100))
    expect(controller.loadOlderBars).not.toHaveBeenCalled()
    expect(line()).toHaveTextContent('The count starts before what fits here')
  })

  it('ends an unfinished request when the chart is left', async () => {
    const view = render(<Layer />)
    await ask(countFrom(100))
    view.unmount()
    expect(useWholeCount.getState().request).toBeNull()
  })

  it('keeps the candles above the line, and frees the height afterwards', async () => {
    render(<Layer />)
    await ask()
    expect(controller.setFooterTop).toHaveBeenLastCalledWith(expect.any(Number))
    await userEvent.click(screen.getByRole('button', { name: 'Back to the newest bars' }))
    expect(controller.setFooterTop).toHaveBeenLastCalledWith(null)
  })

  it('gives the focus to the chart after "Back"', async () => {
    host.tabIndex = 0
    render(<Layer />)
    await ask()
    await userEvent.click(screen.getByRole('button', { name: 'Back to the newest bars' }))
    expect(document.activeElement).toBe(host)
  })

  it('has buttons 40 px high and short words on a phone', async () => {
    useUi.setState({ layoutMode: 'phone' })
    render(<Layer />)
    await ask(countFrom(2500, 200, 100_000))
    expect(line()).toHaveTextContent('The whole count, log scale')
    for (const name of ['Normal scale', 'Newest bars'])
      expect(screen.getByRole('button', { name })).toHaveClass('h-10')
  })

  it('stands in a row beside the chart on a phone, and covers nothing of it', async () => {
    useUi.setState({ layoutMode: 'phone' })
    const row = document.body.appendChild(document.createElement('div'))
    const props = { counts: null, hasOlder: true, loadingOlder: false, row }
    const onRetry = vi.fn()
    const view = render(<WholeCountLayer {...props} olderFailed={false} />)
    await ask(countFrom(100))
    expect(row).toHaveTextContent('Loading older prices to show the whole count')
    // Nothing else on a phone says that the page failed, or asks for it again.
    view.rerender(<WholeCountLayer {...props} olderFailed onRetry={onRetry} />)
    expect(row).toHaveTextContent('Older prices could not be loaded')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(onRetry).toHaveBeenCalled()
    expect(controller.labels.setReserved).not.toHaveBeenCalled()
    expect(controller.setFooterTop).not.toHaveBeenCalled()
    row.remove()
  })
})
