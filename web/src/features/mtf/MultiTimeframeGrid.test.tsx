import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fakeApi } from '@/test/fakeApi'
import { instruments, resetStores } from '@/test/fixtures'
import {
  MTF_INSTRUMENT,
  mtfSummary,
  seedCandles,
  mtfBars,
  MTF_TIMEFRAMES,
} from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { MultiTimeframeGrid } from '@/features/mtf/MultiTimeframeGrid'
import { useUi } from '@/stores/ui'

// jsdom has no canvas: the chart is a stand-in that shows its timeframe and its legend slots.
vi.mock('@/features/chart/ChartView', () => ({
  ChartView: ({
    timeframe,
    legendExtra,
  }: {
    timeframe: string
    legendExtra?: { owner: string; node: React.ReactNode }[]
  }) => (
    <div role="group" aria-label={`chart ${timeframe}`}>
      {legendExtra?.map((s) => (
        <div key={s.owner}>{s.node}</div>
      ))}
    </div>
  ),
}))

const cme = instruments.find((i) => i.key === MTF_INSTRUMENT)!

beforeEach(() => {
  resetStores()
  useUi.setState({
    instrument: MTF_INSTRUMENT,
    timeframe: '1d',
    layoutMode: 'desktop',
    chartLayout: 'grid',
  })
})
afterEach(() => vi.unstubAllGlobals())

function mount() {
  return render(
    <Providers
      seed={(c) => {
        const bars = mtfBars()
        for (const tf of MTF_TIMEFRAMES) seedCandles(c, MTF_INSTRUMENT, tf, bars[tf])
      }}
    >
      <MultiTimeframeGrid instrument={cme} />
    </Providers>,
  )
}

const SUMMARY = '/analysis/summary?instrument=BTC%40cme-continuous&focus_tf=1d'

describe('MultiTimeframeGrid', () => {
  it('shows four charts in reading order, the highest timeframe first', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ conflicts: 1 })] })
    mount()
    const group = screen.getByRole('group', { name: 'Four timeframes' })
    const names = within(group)
      .getAllByRole('group', { name: /^chart / })
      .map((c) => c.getAttribute('aria-label'))
    expect(names).toEqual(['chart 1w', 'chart 1d', 'chart 4h', 'chart 1h'])
  })

  it('asks for one analysis summary and no per-timeframe scenario lists', async () => {
    const calls = fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ conflicts: 1 })] })
    mount()
    expect(await screen.findByText(/Conflict/)).toBeInTheDocument()
    const paths = calls.map((c) => c.path)
    expect(paths.filter((p) => p.startsWith('/analysis/summary'))).toHaveLength(1)
    expect(paths.filter((p) => p.startsWith('/scenarios'))).toHaveLength(0)
    expect(paths.filter((p) => p.startsWith('/candles'))).toHaveLength(0)
  })

  it('shows the conflict in the banner, and Show selects the count', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ conflicts: 1 })] })
    mount()
    await userEvent.click(
      await screen.findByRole('button', { name: /show the 4h and 1h conflict/i }),
    )
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-4h-1' })
  })

  it('says the timeframes agree when they do', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ conflicts: 0 })] })
    mount()
    expect(await screen.findByText('Timeframes agree')).toBeInTheDocument()
  })

  it('offers a retry when the analysis fails, and keeps the charts', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [500, { detail: 'down' }] })
    mount()
    expect(await screen.findByText('Could not load the analysis.')).toBeInTheDocument()
    expect(screen.getByRole('group', { name: 'chart 4h' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
  })

  it('says so when the instrument is not analysed', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ analysed: false })] })
    mount()
    expect(await screen.findByText(/Not analysed: wave counts are off/)).toBeInTheDocument()
  })

  it('asks for the tree through the selected count, and keeps the selection when the main timeframe changes', async () => {
    useUi.getState().select({ kind: 'scenario', id: 'scn-4h-2' })
    const calls = fakeApi({
      'GET /analysis/summary?instrument=BTC%40cme-continuous&focus=scn-4h-2&focus_tf=1d': [
        200,
        mtfSummary({ focus: 'scn-4h-2' }),
      ],
    })
    mount()
    await userEvent.click(await screen.findByRole('button', { name: 'Make 4h the main timeframe' }))
    expect(useUi.getState().timeframe).toBe('4h')
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-4h-2' })
    expect(calls[0]!.path).toContain('focus=scn-4h-2')
  })

  it('goes back to one chart', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary()] })
    mount()
    await userEvent.click(screen.getByRole('button', { name: '1 chart' }))
    expect(useUi.getState().chartLayout).toBe('single')
  })
})
