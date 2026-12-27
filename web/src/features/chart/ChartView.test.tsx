import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { ChartView } from '@/features/chart/ChartView'
import type { CandlesState } from '@/features/chart/useCandles'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { fixtureBars } from '@/test/candles'
import { instruments } from '@/test/fixtures'

vi.mock('@/features/chart/PriceChart', () => ({
  PriceChart: ({
    children,
    candles,
  }: {
    children: React.ReactNode
    candles: { history: unknown[] }
  }) => (
    <div data-testid="chart" data-bars={candles.history.length}>
      {children}
    </div>
  ),
}))
vi.mock('@/features/chart/ChartLegend', () => ({ ChartLegend: () => <div>legend</div> }))

const history = fixtureBars({ count: 20, tf: '1d' })
function candles(over: Partial<CandlesState> = {}): CandlesState {
  return {
    key: 'k',
    status: 'success',
    error: null,
    history,
    recent: [],
    hasOlder: true,
    loadingOlder: false,
    olderError: null,
    loadOlder: vi.fn(),
    retry: vi.fn(),
    refreshRecent: vi.fn(),
    ...over,
  }
}

function view(state: CandlesState) {
  return render(
    <ChartView
      instrument={instruments[0]!}
      timeframe="1d"
      candles={state}
      live={{ store: createLiveTailStore(), status: 'live' }}
      panes={{ volume: true, rsi: false, macd: false }}
      feedStale={false}
    />,
  )
}

describe('ChartView', () => {
  it('shows the chart on success', () => {
    view(candles())
    expect(screen.getByTestId('chart')).toHaveAttribute('data-bars', '20')
    expect(screen.getByText('legend')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows a skeleton while loading', () => {
    view(candles({ status: 'pending', history: [] }))
    expect(screen.getByRole('status', { name: /loading chart/i })).toBeInTheDocument()
  })

  it('shows the error with a retry that calls retry', async () => {
    const state = candles({ status: 'error', history: [], error: new Error('down') })
    view(state)
    expect(screen.getByRole('alert')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(state.retry).toHaveBeenCalled()
  })

  it('shows the empty state when no bars are stored', () => {
    view(candles({ history: [] }))
    expect(screen.getByRole('heading', { name: 'No candles yet' })).toBeInTheDocument()
  })

  it('shows the loading-older chip', () => {
    view(candles({ loadingOlder: true }))
    expect(screen.getByText('Loading older bars…')).toBeInTheDocument()
  })

  it('shows one loading message while "Whole count" loads older prices', () => {
    useWholeCount.setState({ loading: true })
    view(candles({ loadingOlder: true }))
    expect(screen.queryByText('Loading older bars…')).not.toBeInTheDocument()
    useWholeCount.getState().clear()
  })

  it('shows the older-error chip, whose button retries', async () => {
    const state = candles({ olderError: new Error('x') })
    view(state)
    expect(screen.getByText('Older bars could not be loaded')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(state.retry).toHaveBeenCalled()
  })
})
