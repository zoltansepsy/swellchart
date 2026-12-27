import { onlineManager, type QueryClient } from '@tanstack/react-query'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { Outlet, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BacktestsScreen } from '@/features/backtests/BacktestsScreen'
import { settingsKeys } from '@/features/settings/queries'
import {
  finishedRuns,
  fixtureEstimate,
  fixtureRun,
  fixtureSummary,
  NOW,
  queuedRun,
  runList,
  seedBacktests,
  trimmedEstimate,
} from '@/test/backtestFixtures'
import { noCalibration, seedCalibration } from '@/test/calibrationFixtures'
import { connected, figures, seedAccount } from '@/test/accountFixtures'
import { fakeApi, type FakeCall } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { userSettings } from '@/test/settingsFixtures'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(() => {
  resetStores()
  // The form reads today's date; only the date is faked.
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(NOW)
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

let location = ''
function Spy() {
  const l = useLocation()
  useEffect(() => {
    location = l.pathname + l.search
  }, [l])
  return <Outlet />
}

function show(seed: (c: QueryClient) => void, path = '/backtests') {
  return render(
    <Providers
      path={path}
      seed={seed}
      screens={[
        { path: 'backtests', element: <BacktestsScreen /> },
        { path: 'backtests/:id', element: <p>the run</p> },
      ]}
    >
      <Spy />
    </Providers>,
  )
}

const empty = (c: QueryClient) => seedBacktests(c, { runs: [], estimate: fixtureEstimate() })
const posts = (calls: FakeCall[]) => calls.filter((c) => c.method === 'POST')
const review = () => screen.getByRole('button', { name: 'Review and start' })
const openDialog = async () => {
  await userEvent.click(review())
  return screen.getByRole('alertdialog')
}
const confirm = () => screen.getByRole('button', { name: 'Start backtest' })

describe('BacktestsScreen', () => {
  it('sends nothing on load, with ?new=1 or while the form is changed', async () => {
    const calls = fakeApi({})
    show(
      (c) => seedBacktests(c, { runs: finishedRuns(), estimate: fixtureEstimate() }),
      '/backtests?new=1',
    )
    await userEvent.click(screen.getByRole('button', { name: /^15m/ }))
    await userEvent.click(screen.getByRole('button', { name: 'All data' }))
    expect(posts(calls).filter((c) => c.path === '/backtests')).toEqual([])
  })

  it('shows the form on an empty list, and no calibration link to a trader', () => {
    fakeApi({})
    show(empty)
    expect(screen.getByRole('heading', { name: 'Nothing tested yet' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'New backtest' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Calibration/ })).toBeNull()
  })

  it('links an admin to Calibration with what is in force', () => {
    fakeApi({})
    show((c) => {
      seedBacktests(c, { role: 'admin', runs: finishedRuns() })
      seedCalibration(c, { calibration: noCalibration })
    })
    expect(screen.getByRole('link', { name: /Calibration/ })).toHaveTextContent('(none yet)')
  })

  it('does not start without an estimate', () => {
    fakeApi({ 'POST /backtests/estimate': () => new Promise<never>(() => {}) })
    show((c) => seedBacktests(c, { runs: [] }))
    expect(review()).toBeDisabled()
    expect(screen.getByText('Working out the estimate…')).toBeInTheDocument()
  })

  it('sends one body once, however often it is confirmed, and opens the run', async () => {
    const calls = fakeApi({
      'POST /backtests': [201, queuedRun()],
      'GET /backtests': [200, { runs: [] }],
    })
    show(empty)
    await openDialog()
    fireEvent.click(confirm())
    fireEvent.click(confirm())
    expect(await screen.findByText('the run')).toBeInTheDocument()
    expect(location).toBe('/backtests/8')
    expect(posts(calls)).toEqual([
      {
        method: 'POST',
        path: '/backtests',
        body: {
          start: '2018-01-01',
          end: '2026-12-21',
          equity_usd: 25000,
          timeframes: ['1h', '4h', '1d', '1w'],
        },
      },
    ])
  })

  it('opens the queued run when the answer was lost', async () => {
    fakeApi({
      'POST /backtests': () => {
        throw new TypeError('offline')
      },
      'GET /backtests': [200, { runs: [fixtureSummary({ id: 12, status: 'queued' })] }],
    })
    show(empty)
    await openDialog()
    await userEvent.click(confirm())
    expect(await screen.findByText('the run')).toBeInTheDocument()
    expect(location).toBe('/backtests/12')
  })

  it('links to the run that is in the way of a second one', async () => {
    fakeApi({
      'POST /backtests': [409, { detail: 'You already have a backtest queued or running' }],
      'GET /backtests': [200, { runs: [fixtureRun({ id: 9, status: 'running' })] }],
    })
    show(empty)
    const dialog = await openDialog()
    await userEvent.click(confirm())
    expect(await within(dialog).findByRole('link', { name: 'Open #9' })).toHaveAttribute(
      'href',
      '/backtests/9',
    )
  })

  it('says when the range was trimmed and when no service has reported', () => {
    fakeApi({})
    show((c) => seedBacktests(c, { runs: [], estimate: trimmedEstimate() }))
    expect(screen.getByText(/There is 1m price data only from/)).toBeInTheDocument()
    expect(screen.getByText(/The backtest service has not reported yet/)).toBeInTheDocument()
  })

  it('hides the form while a run is active', () => {
    fakeApi({})
    show((c) => seedBacktests(c, { runs: runList() }), '/backtests?new=1')
    expect(screen.getByRole('link', { name: '#9 is queued' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'New backtest' })).toBeNull()
    expect(screen.getByRole('button', { name: 'New backtest' })).toBeDisabled()
  })
  it('opens the form above a long list, with the focus on it, and gives it back', async () => {
    fakeApi({})
    const runs = Array.from({ length: 20 }, (_, i) => fixtureSummary({ id: 40 - i }))
    show((c) => seedBacktests(c, { runs, estimate: fixtureEstimate() }))
    await userEvent.click(screen.getByRole('button', { name: 'New backtest' }))
    const heading = screen.getByRole('heading', { name: 'New backtest' })
    expect(heading).toHaveFocus()
    const list = screen.getByRole('list', { name: 'Your backtests' })
    expect(heading.compareDocumentPosition(list) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(screen.getByRole('button', { name: 'New backtest' })).toHaveFocus()
  })

  it('takes the focus to the form that "Run again" opens', () => {
    fakeApi({})
    show(
      (c) => seedBacktests(c, { runs: finishedRuns(), estimate: fixtureEstimate() }),
      '/backtests?new=1&from=2024-01-01',
    )
    expect(screen.getByRole('heading', { name: 'New backtest' })).toHaveFocus()
  })

  it('does not advise loading older data when only the end was cut', () => {
    fakeApi({})
    show((c) =>
      seedBacktests(c, {
        runs: [],
        estimate: fixtureEstimate({ end: '2026-12-01', trim_reason: 'Trimmed.' }),
      }),
    )
    expect(screen.getByText(/There is 1m price data only from/)).not.toHaveTextContent('older')
  })
})

describe('the equity the form starts from', () => {
  const withSource = (source: 'manual' | 'bybit', equity: number | null) => (c: QueryClient) => {
    empty(c)
    c.setQueryData(settingsKeys.mine, {
      ...userSettings,
      risk: { ...userSettings.risk, equity_source: source },
    })
    seedAccount(c, {
      account: {
        ...connected(),
        figures: figures({ equity_source: source, equity_usd: equity }),
      },
    })
  }
  const input = () => screen.getByRole('spinbutton', { name: /equity/i })

  it('is the own figure with the manual source', () => {
    fakeApi({})
    show(withSource('manual', 20000))
    expect(input()).toHaveValue(userSettings.risk.account_equity_usd)
    expect(screen.queryByText(/From your Bybit account/)).toBeNull()
  })

  it('is the account figure with the Bybit source', () => {
    fakeApi({})
    show(withSource('bybit', 20000.004))
    expect(input()).toHaveValue(20000)
    expect(screen.getByText(/^From your Bybit account, read /)).toBeInTheDocument()
  })

  it('is empty, never the own figure, when the account has none', () => {
    fakeApi({})
    show(withSource('bybit', null))
    expect(input()).toHaveValue(null)
  })

  // Right after the switch, the held account answer is still of the other source.
  const behind = (c: QueryClient) => {
    withSource('bybit', 15_000)(c)
    seedAccount(c, { account: { ...connected(), figures: figures() } })
  }

  it('waits for an answer about the Bybit account, and never labels the own figure so', async () => {
    let answer!: (r: Response) => void
    vi.stubGlobal('fetch', () => new Promise<Response>((resolve) => (answer = resolve)))
    show(behind)
    await waitFor(() => expect(answer).toBeDefined())
    expect(screen.queryByRole('spinbutton', { name: /equity/i })).toBeNull()
    const account = {
      ...connected(),
      figures: figures({ equity_source: 'bybit', equity_usd: 20_000 }),
    }
    await act(async () => answer(Response.json(account)))
    expect(await screen.findByRole('spinbutton', { name: /equity/i })).toHaveValue(20000)
    expect(screen.getByText(/^From your Bybit account/)).toBeInTheDocument()
  })

  it('opens without a figure when the account request fails', async () => {
    fakeApi({ 'GET /account': [500, { detail: 'no' }] })
    show(behind)
    const field = await screen.findByRole('spinbutton', { name: /equity/i }, { timeout: 5000 })
    expect(field).toHaveValue(null)
    expect(screen.queryByText(/From your Bybit account/)).toBeNull()
  })

  describe('without a connection', () => {
    afterEach(() => onlineManager.setOnline(true))

    const field = () => screen.findByRole('spinbutton', { name: /equity/i })

    it('opens without a figure', async () => {
      onlineManager.setOnline(false)
      fakeApi({})
      show(behind)
      expect(await field()).toHaveValue(null)
    })

    it('keeps the form and what was typed when the connection returns', async () => {
      onlineManager.setOnline(false)
      const asked = vi.fn()
      vi.stubGlobal('fetch', (url: unknown) => {
        asked(String(url))
        return new Promise<Response>(() => {})
      })
      show(behind)
      await userEvent.type(await field(), '5000')
      await act(async () => onlineManager.setOnline(true))
      await waitFor(() => expect(asked).toHaveBeenCalled())
      expect(input()).toHaveValue(5000)
    })
  })
})
