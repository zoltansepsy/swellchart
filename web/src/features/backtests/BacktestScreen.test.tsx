import type { QueryClient } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Outlet } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { backtestKeys } from '@/features/backtests/api'
import { BacktestScreen } from '@/features/backtests/BacktestScreen'
import { ApiError } from '@/lib/api'
import type { Backtest } from '@/lib/backtests'
import {
  cancelledRun,
  failedRun,
  queuedRun,
  runningRun,
  seedBacktests,
} from '@/test/backtestFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedError } from '@/test/seed'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function show(seed: (c: QueryClient) => void, path = '/backtests/8') {
  return render(
    <Providers
      path={path}
      seed={seed}
      screens={[{ path: 'backtests/:id', element: <BacktestScreen /> }]}
    >
      <Outlet />
    </Providers>,
  )
}

const run = (r: Backtest) => show((c) => seedBacktests(c, { run: r }))
const cancel = () => screen.getByRole('button', { name: 'Cancel backtest' })

describe('BacktestScreen', () => {
  it('says why a queued run waits', () => {
    run(queuedRun({ detail: 'Another backtest is running.' }))
    expect(screen.getByText('Another backtest is running.')).toBeInTheDocument()
    expect(screen.getByText(/It will take about/)).toBeInTheDocument()
  })

  it('shows the years of a running run', () => {
    run(runningRun())
    expect(screen.getByRole('progressbar', { name: 'Backtest 8 progress' })).toBeInTheDocument()
    expect(screen.getByText(/2 of 9 years finished/)).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Years' }).children).toHaveLength(9)
  })

  it('shows the error of a failed run and offers it again', () => {
    run(failedRun())
    expect(screen.getByRole('heading', { name: 'The backtest failed' })).toBeInTheDocument()
    // A year that never started is not "waiting" on a run that has ended.
    expect(screen.queryByText('Waiting')).toBeNull()
    expect(screen.getAllByText('Not run')).toHaveLength(2)
    expect(screen.getByRole('link', { name: 'Run again' }).getAttribute('href')).toContain(
      '/backtests?new=1&from=2018-01-01',
    )
  })

  it('says that a cancelled run has no report', () => {
    run(cancelledRun())
    expect(screen.getByRole('heading', { name: 'The backtest was cancelled' })).toBeInTheDocument()
    expect(screen.getByText(/A report needs every year/)).toBeInTheDocument()
  })

  it.each([
    [queuedRun(), 'It has not started yet'],
    [runningRun(), 'Nothing of it is kept'],
  ])('says what cancelling costs', async (r, text) => {
    run(r)
    await userEvent.click(cancel())
    expect(screen.getByRole('alertdialog')).toHaveTextContent(text)
  })

  it('closes the dialog when the run had already ended', async () => {
    fakeApi({
      'POST /backtests/8/cancel': [409, { detail: 'The run has ended' }],
      'GET /backtests': [200, { runs: [] }],
      'GET /backtests/8': [200, cancelledRun()],
    })
    run(runningRun())
    await userEvent.click(cancel())
    await userEvent.click(screen.getAllByRole('button', { name: 'Cancel backtest' }).at(-1)!)
    expect(
      await screen.findByRole('heading', { name: 'The backtest was cancelled' }),
    ).toBeInTheDocument()
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it.each(['/backtests/99', '/backtests/nope'])('does not find %s', (path) => {
    fakeApi({})
    show((c) => {
      seedBacktests(c)
      seedError(c, backtestKeys.run(99), new ApiError(404, 'No such backtest'))
    }, path)
    expect(screen.getByRole('heading', { name: 'This backtest was not found' })).toBeInTheDocument()
  })
})

describe('what a run was sized with', () => {
  it('names the account figure, when it was read and the fee', () => {
    run(
      queuedRun({
        equity_source: 'bybit',
        equity_read_at: '2026-12-21T14:00:00Z',
        fee_source: 'account',
      }),
    )
    expect(screen.getByText(/^Sized on/)).toHaveTextContent(
      /your Bybit account as read .*\. Fees: your Bybit taker rate\./,
    )
  })

  it('says nothing for a run from before it was stored', () => {
    run(queuedRun({ equity_source: null }))
    expect(screen.queryByText(/^Sized on/)).toBeNull()
  })
})
