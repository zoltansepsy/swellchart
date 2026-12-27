import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { UTCTimestamp } from 'lightweight-charts'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { ChartLegend } from '@/features/chart/ChartLegend'
import { createChartStore, type Snapshot } from '@/features/chart/chartStore'
import type { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { createRegistry } from '@/features/chart/overlays/registry'
import type { ReadoutEntry } from '@/features/chart/overlays/types'
import { useUi } from '@/stores/ui'

const bar = (close: number, over: Partial<Bar> = {}): Bar => ({
  time: 1_797_811_200 as UTCTimestamp,
  open: 100,
  high: 112,
  low: 95,
  close,
  volume: 1234,
  spike: false,
  ...over,
})
const snap = (b: Bar, prevClose: number | null = 100, extra: Partial<Snapshot> = {}): Snapshot => ({
  index: 5,
  bar: b,
  prevClose,
  rsi: null,
  macd: null,
  ...extra,
})

/** The legend reads the price scale's width to keep clear of the axis. */
function fakeChart(axisWidth: number) {
  return {
    priceScale: () => ({ width: () => axisWidth }),
    timeScale: () => ({ subscribeSizeChange: vi.fn(), unsubscribeSizeChange: vi.fn() }),
  } as unknown as ChartContextValue['chart']
}

function setup(decimals = 2, axisWidth = 70) {
  const store = createChartStore()
  const readoutSlots = createRegistry<string, ReadoutEntry>()
  const value = {
    chart: fakeChart(axisWidth),
    controller: {
      setLegendBottom: vi.fn(),
      labels: { setReserved: vi.fn() },
    } as unknown as ChartController,
    store,
    decimals,
    timeframe: '1d',
    readoutSlots,
    summaryLines: createRegistry<string, string>(),
  } as unknown as ChartContextValue
  const utils = render(
    <ChartContext.Provider value={value}>
      <ChartLegend name="BTCUSDT · Binance spot" stream="live" feedStale={false} />
    </ChartContext.Provider>,
  )
  return { store, readoutSlots, ...utils }
}

beforeEach(() => {
  useUi.setState(useUi.getInitialState(), true)
})

describe('ChartLegend', () => {
  it('shows the latest bar with the instrument decimals and the change arrow', () => {
    const { store } = setup()
    act(() => store.setState({ latest: snap(bar(105)) }))
    const readout = screen.getByTestId('readout')
    expect(readout).toHaveTextContent('O 100.00')
    expect(readout).toHaveTextContent('H 112.00')
    expect(readout).toHaveTextContent('L 95.00')
    expect(readout).toHaveTextContent('C 105.00')
    expect(readout).toHaveTextContent('+5.00%')
    expect(readout).toHaveTextContent('V 1.2K')
    expect(screen.getByText('BTCUSDT · Binance spot · 1d')).toBeInTheDocument()
    expect(screen.getByText('Live')).toBeInTheDocument()
  })

  it('uses zero decimals when the instrument has them', () => {
    const { store } = setup(0)
    act(() => store.setState({ latest: snap(bar(105)) }))
    expect(screen.getByTestId('readout')).toHaveTextContent('C 105')
    expect(screen.getByTestId('readout')).not.toHaveTextContent('105.00')
  })

  it('replaces the latest values with the crosshair values', () => {
    const { store } = setup()
    act(() => store.setState({ latest: snap(bar(105)), crosshair: snap(bar(90), 100) }))
    expect(screen.getByTestId('readout')).toHaveTextContent('C 90.00')
    expect(screen.getByTestId('readout')).toHaveTextContent('−10.00%')
  })

  it('marks a spike with a word', () => {
    const { store } = setup()
    act(() => store.setState({ latest: snap(bar(105, { spike: true })) }))
    expect(screen.getByTestId('readout')).toHaveTextContent('Spike')
  })

  it('shows a slot only when a provider returns a level, with the right sign', () => {
    const { store, readoutSlots } = setup()
    act(() => store.setState({ latest: snap(bar(100)) }))
    expect(screen.queryByTestId('distances')).not.toBeInTheDocument()
    act(() => {
      readoutSlots.set('invalidation:a', { slot: 'invalidation', provider: () => ({ price: 90 }) })
      readoutSlots.set('target:a', {
        slot: 'target',
        provider: () => ({ price: 120, label: 'T1' }),
      })
      readoutSlots.set('gap:a', { slot: 'gap', provider: () => null })
    })
    const distances = screen.getByTestId('distances')
    expect(distances).toHaveTextContent('Inv 90.00 −10.00%')
    expect(distances).toHaveTextContent('T1 120.00 +20.00%')
    expect(distances).not.toHaveTextContent('Gap')
  })

  it('shows the nearest level when several overlays fill a slot', () => {
    const { store, readoutSlots } = setup()
    act(() => {
      store.setState({ latest: snap(bar(100)) })
      readoutSlots.set('gap:cme', {
        slot: 'gap',
        provider: () => ({ price: 130, label: 'CME gap' }),
      })
      readoutSlots.set('gap:fvg', { slot: 'gap', provider: () => ({ price: 97, label: 'FVG' }) })
    })
    expect(screen.getByTestId('distances')).toHaveTextContent('FVG 97.00 −3.00%')
    expect(screen.getByTestId('distances')).not.toHaveTextContent('CME gap')
    act(() => readoutSlots.delete('gap:fvg'))
    expect(screen.getByTestId('distances')).toHaveTextContent('CME gap 130.00 +30.00%')
  })

  it('measures distances from the crosshair price when there is one', () => {
    const { store, readoutSlots } = setup()
    act(() => {
      store.setState({ latest: snap(bar(100)), crosshair: snap(bar(100)), crosshairPrice: 200 })
      readoutSlots.set('target:a', { slot: 'target', provider: () => ({ price: 220 }) })
    })
    expect(screen.getByTestId('distances')).toHaveTextContent('Target 220.00 +10.00%')
  })

  it('toggles panes with the chips and shows aria-pressed', async () => {
    setup()
    const user = userEvent.setup()
    const rsi = screen.getByRole('button', { name: 'RSI' })
    expect(screen.getByRole('button', { name: 'Vol' })).toHaveAttribute('aria-pressed', 'true')
    expect(rsi).toHaveAttribute('aria-pressed', 'false')
    await user.click(rsi)
    expect(useUi.getState().panes.rsi).toBe(true)
    expect(rsi).toHaveAttribute('aria-pressed', 'true')
  })

  it('shows RSI and MACD values when those panes are on', () => {
    const { store } = setup()
    useUi.setState({ panes: { volume: true, rsi: true, macd: true } })
    act(() =>
      store.setState({
        latest: snap(bar(105), 100, {
          rsi: 54.213,
          macd: { macd: 120.5, signal: 98.3, hist: 22.2 },
        }),
      }),
    )
    const readout = screen.getByTestId('readout')
    expect(within(readout).getByText('RSI 54.21')).toBeInTheDocument()
    expect(readout).toHaveTextContent('MACD 120.50 / 98.30 / 22.20')
  })
})

describe('ChartLegend width', () => {
  it('leaves room for the price axis as wide as it really is', () => {
    const { container } = setup(2, 120)
    const box = container.firstElementChild as HTMLElement
    // The axis (120 px, widened by a level tag) and a margin on each side.
    expect(box.style.maxWidth).toBe('calc(100% - 136px)')
  })
  it('never gives the axis less than a minimum', () => {
    const { container } = setup(2, 0)
    expect((container.firstElementChild as HTMLElement).style.maxWidth).toBe('calc(100% - 80px)')
  })
})

describe('ChartLegend status', () => {
  it('says Stale with a warning when the feed is stale', () => {
    const store = createChartStore()
    const value = {
      chart: fakeChart(70),
      controller: {
        setLegendBottom: vi.fn(),
        labels: { setReserved: vi.fn() },
      } as unknown as ChartController,
      store,
      decimals: 2,
      timeframe: '1h',
      readoutSlots: createRegistry<string, ReadoutEntry>(),
    } as unknown as ChartContextValue
    render(
      <ChartContext.Provider value={value}>
        <ChartLegend name="ES" stream="unavailable" feedStale />
      </ChartContext.Provider>,
    )
    expect(screen.getByText('Stale')).toBeInTheDocument()
  })

  it('says Closed bars without a stream', () => {
    const store = createChartStore()
    const value = {
      chart: fakeChart(70),
      controller: {
        setLegendBottom: vi.fn(),
        labels: { setReserved: vi.fn() },
      } as unknown as ChartController,
      store,
      decimals: 2,
      timeframe: '1h',
      readoutSlots: createRegistry<string, ReadoutEntry>(),
    } as unknown as ChartContextValue
    render(
      <ChartContext.Provider value={value}>
        <ChartLegend name="ES" stream="unavailable" feedStale={false} />
      </ChartContext.Provider>,
    )
    expect(screen.getByText('Closed bars')).toHaveAttribute(
      'title',
      'No live stream for this market; updated every minute',
    )
  })
})

describe('ChartLegend with late data', () => {
  function renderLegend(props: { feedStale?: boolean; statusOverride?: string }) {
    const value = {
      chart: fakeChart(70),
      controller: {
        setLegendBottom: vi.fn(),
        labels: { setReserved: vi.fn() },
      } as unknown as ChartController,
      store: createChartStore(),
      decimals: 2,
      timeframe: '1h',
      readoutSlots: createRegistry<string, ReadoutEntry>(),
    } as unknown as ChartContextValue
    render(
      <ChartContext.Provider value={value}>
        <ChartLegend
          name="BTC"
          stream="unavailable"
          feedStale={false}
          delay="about 8 h"
          {...props}
        />
      </ChartContext.Provider>,
    )
  }

  it('says how late next to the status', () => {
    renderLegend({})
    expect(screen.getByText('Closed bars · about 8 h late')).toHaveAttribute(
      'title',
      "This market's data arrives about 8 h late",
    )
  })

  it('says it beside Stale too', () => {
    renderLegend({ feedStale: true })
    expect(screen.getByText('Stale · about 8 h late')).toHaveAttribute(
      'title',
      "The data feed is stale. This market's data arrives about 8 h late",
    )
  })

  it('leaves it out in a replay', () => {
    renderLegend({ statusOverride: 'Replay: bars up to 10:00' })
    expect(screen.queryByText(/late/)).toBeNull()
  })
})
