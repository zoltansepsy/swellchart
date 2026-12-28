import { act, render, screen } from '@testing-library/react'
import { StrictMode, type ReactNode } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ChartScreen } from '@/features/chart/ChartScreen'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { useMoveFocus } from '@/features/news/moves/focus'
import { resetStores } from '@/test/fixtures'
import { move } from '@/test/moveFixtures'
import { MTF_INSTRUMENT } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

const candlesHook = vi.hoisted(() => vi.fn())
const liveHook = vi.hoisted(() => vi.fn())
/** When a page of older candles last failed; 0: none has. */
const older = vi.hoisted(() => ({ failedAt: 0 }))

vi.mock('@/features/chart/useCandles', () => ({
  useCandles: (...args: unknown[]) => {
    // A test may name the status of its first render.
    const status = (candlesHook(...args) as string | undefined) ?? 'pending'
    const olderError = older.failedAt ? new Error('older') : null
    return { status, olderError, olderErrorAt: older.failedAt, refreshRecent: () => undefined }
  },
}))
vi.mock('@/features/prices/useLiveCandles', () => ({
  useLiveCandles: (...args: unknown[]) => {
    liveHook(...args)
    return { status: 'idle' }
  },
}))
vi.mock('@/features/scenarios/chart/useChartScenarios', () => ({
  useChartScenarios: () => ({ status: 'pending', all: [], shown: [], highlighted: [] }),
}))
vi.mock('@/features/chart/ChartView', () => ({
  ChartView: ({ overlays }: { overlays?: ReactNode }) => (
    <div role="group" aria-label="single chart">
      {overlays}
    </div>
  ),
}))
vi.mock('@/features/chart/bar/PhoneRows', () => ({ PhoneRows: () => null }))
vi.mock('@/features/chart/bar/DesktopRows', () => ({ DesktopRows: () => null }))
vi.mock('@/features/context/chart/ReleaseLayer', () => ({ ReleaseLayer: () => null }))
vi.mock('@/features/news/chart/NewsLayer', () => ({ NewsLayer: () => null }))
vi.mock('@/features/news/moves/chart/MovesLayer', () => ({ MovesLayer: () => null }))
vi.mock('@/features/gaps/chart/ChartMarketOverlays', () => ({ ChartMarketOverlays: () => null }))
vi.mock('@/features/roadmap/chart/RoadMapLayer', () => ({ RoadMapLayer: () => null }))
vi.mock('@/features/scenarios/chart/WholeCountLayer', () => ({ WholeCountLayer: () => null }))
vi.mock('@/features/plans/chart/PlanLayer', () => ({
  PlanLayer: () => <div role="group" aria-label="plan layer" />,
}))
vi.mock('@/features/mtf/ChartModes', () => ({
  default: ({ grid }: { grid: boolean }) => (
    <div role="group" aria-label={grid ? 'grid mode' : 'replay mode'} />
  ),
}))

beforeEach(() => {
  resetStores()
  candlesHook.mockClear()
  liveHook.mockClear()
  useUi.setState({ instrument: MTF_INSTRUMENT, timeframe: '1h', layoutMode: 'desktop' })
})

const view = () =>
  render(
    <Providers path="/chart">
      <ChartScreen />
    </Providers>,
  )

describe('ChartScreen modes', () => {
  it('shows one chart by default and loads its own data', async () => {
    view()
    expect(await screen.findByRole('group', { name: 'single chart' })).toBeInTheDocument()
    expect(candlesHook.mock.lastCall?.[0]).toBe(MTF_INSTRUMENT)
  })

  it.each(['desktop', 'phone'] as const)(
    'paints its skeleton once before it mounts the chart, in the chart’s place (%s)',
    async (layoutMode) => {
      let paint = () => {}
      vi.spyOn(window, 'requestAnimationFrame').mockImplementation((frame) => {
        paint = () => frame(0)
        return 1
      })
      useUi.setState({ layoutMode })
      view()
      const skeleton = screen.getByRole('status', { name: 'Loading chart' })
      const place = skeleton.parentElement
      expect(screen.queryByRole('group', { name: 'single chart' })).toBeNull()

      act(() => paint())
      const chart = await screen.findByRole('group', { name: 'single chart' })
      expect(chart.parentElement).toBe(place)
      vi.restoreAllMocks()
    },
  )

  it('mounts the chart at once on a return to it', async () => {
    const first = view()
    await screen.findByRole('group', { name: 'single chart' })
    first.unmount()

    view()
    expect(screen.getByRole('group', { name: 'single chart' })).toBeInTheDocument()
  })

  it('draws the selected plan on the live chart', async () => {
    view()
    const chart = await screen.findByRole('group', { name: 'single chart' })
    expect(chart).toContainElement(screen.getByRole('group', { name: 'plan layer' }))
  })

  it.each([
    ['grid', () => useUi.setState({ chartLayout: 'grid' })],
    ['replay', () => useReplay.getState().start(MTF_INSTRUMENT, 1_000)],
  ])('draws no plan in %s', async (mode, enter) => {
    enter()
    view()
    expect(await screen.findByRole('group', { name: `${mode} mode` })).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'plan layer' })).toBeNull()
  })

  it('shows the grid on a desktop, and its own chart loads nothing', async () => {
    useUi.setState({ chartLayout: 'grid' })
    view()
    expect(await screen.findByRole('group', { name: 'grid mode' })).toBeInTheDocument()
    expect(candlesHook.mock.lastCall?.[0]).toBeNull()
    expect(liveHook.mock.lastCall?.[0]).toBeUndefined()
  })

  it('shows one chart on a tablet even when the saved layout is the grid', async () => {
    useUi.setState({ chartLayout: 'grid', layoutMode: 'tablet' })
    view()
    expect(await screen.findByRole('group', { name: 'single chart' })).toBeInTheDocument()
  })

  it('shows replay when it is active, and ends it when the instrument changes', async () => {
    useReplay.getState().start(MTF_INSTRUMENT, 1_000)
    view()
    expect(await screen.findByRole('group', { name: 'replay mode' })).toBeInTheDocument()
    act(() => useUi.getState().setInstrument('ES@cme-continuous'))
    expect(useReplay.getState().instrument).toBeNull()
    expect(await screen.findByRole('group', { name: 'single chart' })).toBeInTheDocument()
  })

  it('ends replay when the screen goes away', () => {
    useReplay.getState().start(MTF_INSTRUMENT, 1_000)
    view().unmount()
    expect(useReplay.getState().instrument).toBeNull()
  })
})

describe('an unfinished "Show on chart"', () => {
  const asked = () => move(1, '2026-12-20T06:00:00Z', { instrument: MTF_INSTRUMENT })
  beforeEach(() => {
    useUi.setState({ timeframe: '15m' })
    useMoveFocus.getState().set(asked())
  })

  it('waits for the single chart, also under StrictMode', async () => {
    render(
      <StrictMode>
        <Providers path="/chart">
          <ChartScreen />
        </Providers>
      </StrictMode>,
    )
    await screen.findByRole('group', { name: 'single chart' })
    await act(async () => {})
    expect(useMoveFocus.getState().move).not.toBeNull()
  })

  it.each([
    ['4 charts', () => useUi.setState({ chartLayout: 'grid' })],
    ['a replay', () => useReplay.getState().start(MTF_INSTRUMENT, 1_000)],
    ['the marks switched off', () => useUi.setState({ showMoves: false })],
    ['another timeframe', () => useUi.setState({ timeframe: '1h' })],
    ['another market', () => useUi.setState({ instrument: 'ES@cme-continuous' })],
  ])('ends with %s', async (_, leave) => {
    view()
    await screen.findByRole('group', { name: 'single chart' })
    act(leave)
    expect(useMoveFocus.getState().move).toBeNull()
  })

  it('ends when the page is left', async () => {
    const page = view()
    await screen.findByRole('group', { name: 'single chart' })
    page.unmount()
    await act(async () => {})
    expect(useMoveFocus.getState().move).toBeNull()
  })

  it('ends when older candles fail while it is open, not for a failure from before', async () => {
    older.failedAt = Date.now() - 60_000
    view()
    await screen.findByRole('group', { name: 'single chart' })
    await act(async () => {})
    expect(useMoveFocus.getState().move).not.toBeNull()
    older.failedAt = Date.now() + 1_000
    // Any change the screen reads draws it again, with the new state of its candles.
    act(() => useUi.getState().toggleReleases())
    expect(useMoveFocus.getState().move).toBeNull()
    older.failedAt = 0
  })

  it('ends when the candles failed to load', async () => {
    candlesHook.mockReturnValueOnce('error')
    view()
    await act(async () => {})
    expect(useMoveFocus.getState().move).toBeNull()
  })
})
