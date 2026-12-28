import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TF_SECONDS, withTail } from '@/features/chart/candles'
import type { CandlesState } from '@/features/chart/useCandles'
import { replayDomain } from '@/features/mtf/replay/domain'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { replayLabel } from '@/features/mtf/replay/text'
import type { Timeframe } from '@/lib/contract'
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
    candles,
    replay,
    legendExtra,
  }: {
    timeframe: string
    candles: CandlesState
    replay?: { label: string }
    legendExtra?: { owner: string; node: React.ReactNode }[]
  }) => (
    <div
      role="group"
      aria-label={`chart ${timeframe}`}
      data-label={replay?.label ?? ''}
      data-last={withTail(candles.history, candles.recent).at(-1)?.time ?? ''}
    >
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
    expect(await screen.findByText(/Point different ways/)).toBeInTheDocument()
    const paths = calls.map((c) => c.path)
    expect(paths.filter((p) => p.startsWith('/analysis/summary'))).toHaveLength(1)
    expect(paths.filter((p) => p.startsWith('/scenarios'))).toHaveLength(0)
    expect(paths.filter((p) => p.startsWith('/candles'))).toHaveLength(0)
  })

  it('shows the conflict in the banner, and Show selects the count', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ conflicts: 1 })] })
    mount()
    await userEvent.click(
      await screen.findByRole('button', { name: /show where 4h and 1h differ/i }),
    )
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-4h-1' })
  })

  it('says the timeframes agree when they do', async () => {
    fakeApi({ [`GET ${SUMMARY}`]: [200, mtfSummary({ conflicts: 0 })] })
    mount()
    expect(await screen.findByText('Candle lengths agree')).toBeInTheDocument()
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
    expect(await screen.findByText(/No wave counts: they are switched off/)).toBeInTheDocument()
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

describe('MultiTimeframeGrid replay', () => {
  afterEach(() => useReplay.getState().exit())

  it('moves every chart, label and request to one close when the step timeframe changes', async () => {
    useUi.setState({ timeframe: '1h' })
    const now = Date.parse('2026-12-21T15:00:00Z') / 1000
    const bars = mtfBars()
    const hours = replayDomain(bars['1h'], '1h', now)
    // 13:00 UTC on a day well inside the data: a 1h close that is not a daily close.
    const start = hours.filter((t) => new Date(t * 1000).getUTCHours() === 13).at(-3)!
    const midnight = Math.floor(start / 86_400) * 86_400
    useReplay.getState().start(MTF_INSTRUMENT, now)
    useReplay.getState().setTime(start)
    const calls = fakeApi({})
    mount()

    const drawn = (t: number) => {
      for (const tf of MTF_TIMEFRAMES.filter((x) => x !== '15m') as Timeframe[]) {
        const chart = screen.getByRole('group', { name: `chart ${tf}` })
        const want = bars[tf].filter((b) => b.time + TF_SECONDS[tf] <= t).at(-1)!
        expect(Number(chart.dataset.last)).toBe(want.time)
      }
    }
    await screen.findByRole('group', { name: 'chart 1h' })
    drawn(start)
    const before = calls.length
    await userEvent.click(screen.getByRole('button', { name: 'Make 1d the main timeframe' }))

    drawn(midnight)
    const chart = screen.getByRole('group', { name: 'chart 1h' })
    // The labelled time is the daily close, and the last bar drawn closes exactly then.
    expect(chart.dataset.label).toBe(replayLabel(midnight, '1d'))
    expect(Number(chart.dataset.last) + TF_SECONDS['1h']).toBe(midnight)
    expect(screen.getByTestId('replay-time')).toHaveTextContent(/^through /)
    // Nothing after that time is asked for once the step is 1d.
    await new Promise((resolve) => setTimeout(resolve, 300))
    const asked = calls
      .slice(before)
      .map((c) => new URL(c.path, 'http://x').searchParams.get('as_of'))
      .filter((v): v is string => v !== null)
    expect(asked.length).toBeGreaterThan(0)
    for (const iso of asked) expect(Date.parse(iso) / 1000).toBeLessThanOrEqual(midnight)
  })
})
