import type { QueryClient } from '@tanstack/react-query'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect, type ComponentProps } from 'react'
import { Outlet, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useDefaultInstrument } from '@/app/useDefaultInstrument'
import { PlansScreen } from '@/features/plans/PlansScreen'
import { planKeys } from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { ApiError } from '@/lib/api'
import type { PlanList } from '@/lib/plans'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { match, seedMatches, updateMatch, confirmedMatch } from '@/test/matchFixtures'
import { setViewport } from '@/test/media'
import {
  fixturePlan,
  fixturePortfolio,
  fixtureShortPlan,
  GUARD_PORTFOLIO,
  seedPlanQueries,
} from '@/test/planFixtures'
import { seedError, seedPending } from '@/test/seed'
import { matchKeys } from '@/features/matches/queries'
import { connected, ago, seedAccount } from '@/test/accountFixtures'
import { Providers } from '@/test/Providers'
import { useMatchReview } from '@/stores/matchReview'
import { seedTrend } from '@/test/trendFixtures'
import { useUi } from '@/stores/ui'
import { hints, unlisted } from '@/test/helpHints'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
})
afterEach(() => vi.unstubAllGlobals())

let location = ''
function Spy() {
  const l = useLocation()
  useEffect(() => {
    location = l.pathname + l.search
  }, [l])
  return <Outlet />
}

let client: QueryClient
const capture = (c: QueryClient) => {
  client = c
  seedPlanQueries(c)
}

function show(path = '/plans', seed: ComponentProps<typeof Providers>['seed'] = seedPlanQueries) {
  return render(
    <Providers
      path={path}
      seed={seed}
      screens={[
        { path: 'plans', element: <PlansScreen /> },
        { path: 'chart', element: <p>chart</p> },
      ]}
    >
      <Spy />
    </Providers>,
  )
}

const cards = () => screen.queryAllByRole('article')
const radio = (name: string) => screen.getByRole('radio', { name })

describe('PlansScreen', () => {
  it('lists every word it has a hint for in the help panel', async () => {
    show()
    for (const fold of screen.queryAllByRole('button', { expanded: false })) {
      fireEvent.click(fold)
    }
    expect(hints().length).toBeGreaterThan(5)
    expect(unlisted('plans')).toEqual([])
  })

  it('shows the open plans by default, and keeps the filter in the URL', async () => {
    show()
    expect(cards()).toHaveLength(2)
    expect(radio('Open')).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(radio('Taken'))
    expect(location).toBe('/plans?status=taken')
    expect(cards()).toHaveLength(1)
    await userEvent.click(radio('Open'))
    expect(location).toBe('/plans')
  })

  it('reads the filter from the URL', () => {
    show('/plans?status=closed')
    expect(radio('Closed')).toHaveAttribute('aria-checked', 'true')
    expect(cards()).toHaveLength(1)
  })

  it('shows the trend filter in the header', () => {
    show('/plans', (c) => {
      seedPlanQueries(c)
      seedTrend(c)
    })
    expect(
      screen.getByRole('button', { name: 'Trend filter: up (4 of 4) · size limit 62%' }),
    ).toBeInTheDocument()
  })

  it('warns when the portfolio risk is over the limit', () => {
    show('/plans', (c) => seedPlanQueries(c, { portfolio: GUARD_PORTFOLIO }))
    const banner = screen
      .getAllByRole('status')
      .find((n) => n.textContent?.includes('Portfolio guard'))!
    expect(banner).toHaveTextContent('above your 5% limit')
    expect(banner).toHaveTextContent('Armed and taken plans risk 6.2% of equity')
    expect(banner).toHaveTextContent('$620.00 at risk of $10,000.00 equity')
    expect(banner.textContent.match(/Armed and taken/g)).toHaveLength(1)
  })

  it('asks for the equity when there is none', () => {
    show('/plans', (c) =>
      seedPlanQueries(c, {
        plans: [],
        portfolio: fixturePortfolio({ equity_usd: null, risk_pct: null }),
      }),
    )
    expect(
      screen.getByRole('heading', { name: 'How much money is in your trading account?' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Enter it in Settings' })).toHaveAttribute(
      'href',
      '/settings/risk',
    )
  })

  it('offers the open plans from an empty filter', async () => {
    show('/plans?status=closed', (c) => seedPlanQueries(c, { plans: [fixturePlan()] }))
    expect(screen.getByRole('heading', { name: 'No closed plans' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Show open plans' }))
    expect(location).toBe('/plans')
  })

  it('shows loading, then an error with a retry', async () => {
    show('/plans', (c) => seedPending(c, planKeys.list(planListQuery('open'))))
    expect(screen.getByRole('status', { name: 'Loading trade plans' })).toBeInTheDocument()
  })

  it('retries after an error', async () => {
    fakeApi({
      'GET /plans?status=armed&status=proposed&limit=100': [
        200,
        { plans: [fixturePlan()], portfolio: fixturePortfolio() },
      ],
    })
    show('/plans', (c) =>
      seedError(c, planKeys.list(planListQuery('open')), new ApiError(500, 'down')),
    )
    await userEvent.click(screen.getByRole('button', { name: /try again|retry/i }))
    expect(await screen.findByRole('article')).toBeInTheDocument()
  })

  it.each([
    [{ width: 1440, height: 900 }, 'inspectorOpen'],
    [{ width: 390, height: 844, coarse: true }, 'detailSheetOpen'],
  ] as const)('selects the plan of an alert link', (viewport, surface) => {
    setViewport(viewport)
    show('/plans?plan=102')
    expect(useUi.getState().selection).toEqual({ kind: 'plan', id: '102' })
    expect(useUi.getState()[surface]).toBe(true)
    expect(location).toBe('/plans')
  })

  it('picks the instrument before selecting the linked plan', () => {
    useUi.setState({ instrument: null })
    function Defaults() {
      useDefaultInstrument()
      return <Spy />
    }
    render(
      <Providers
        path="/plans?plan=999"
        seed={seedPlanQueries}
        screens={[{ path: 'plans', element: <PlansScreen /> }]}
      >
        <Defaults />
      </Providers>,
    )
    expect(useUi.getState().instrument).toBe('BTCUSDT@binance-spot')
    // Still selected: the details say it is not found.
    expect(useUi.getState().selection).toEqual({ kind: 'plan', id: '999' })
  })

  it.each([
    ['BTC@cme-continuous', 'BTCUSDT@bybit-perp'],
    ['BTCUSDT@binance-spot', 'BTCUSDT@binance-spot'],
  ])('shows a plan on the chart, from %s', async (from, to) => {
    useUi.setState({ instrument: from, timeframe: '1d', chartLayout: 'grid' })
    useReplay.getState().start(from, 0)
    show('/plans', (c) => seedPlanQueries(c, { plans: [fixtureShortPlan()] }))
    await userEvent.click(screen.getByRole('button', { name: 'Show on chart' }))
    expect(await screen.findByText('chart')).toBeInTheDocument()
    expect(useUi.getState()).toMatchObject({
      instrument: to,
      timeframe: '1h',
      chartLayout: 'single',
      selection: { kind: 'plan', id: '102' },
    })
    expect(useReplay.getState().instrument).toBeNull()
  })

  it('keeps the focus on the heading when the dismissed plan leaves the list', async () => {
    fakeApi({
      'POST /plans/101/dismiss': [200, fixturePlan({ status: 'dismissed' })],
      'GET /plans?status=armed&status=proposed&limit=100': [
        200,
        { plans: [], portfolio: fixturePortfolio() },
      ],
    })
    show('/plans', (c) => seedPlanQueries(c, { plans: [fixturePlan()] }))
    const card = screen.getByRole('article')
    await userEvent.click(within(card).getByRole('button', { name: 'Dismiss' }))
    await userEvent.click(within(card).getByRole('button', { name: 'Dismiss plan' }))
    expect(
      await screen.findByRole('heading', { name: 'No trade plans right now' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()
  })
})

describe('a plan that leaves the filter under an open form', () => {
  // The bar closed: the plan expired and the open list no longer holds it.
  function expire() {
    const plan = fixturePlan({ status: 'expired' })
    const key = planKeys.list(planListQuery('open'))
    act(() => {
      client.setQueryData(planKeys.one('101'), plan)
      const page = client.getQueryData<PlanList>(key)!
      client.setQueryData(key, { ...page, plans: page.plans.filter((p) => p.id !== 101) })
    })
  }
  const card = () => cards().find((c) => c.textContent.includes('Plan 101'))!

  it('keeps the card, the text and the focus until the form closes', async () => {
    fakeApi({ 'GET /plans/101': [200, fixturePlan({ status: 'expired' })] })
    show('/plans', capture)
    await userEvent.click(within(card()).getByRole('button', { name: 'Mark as taken' }))
    await userEvent.type(screen.getByLabelText('Notes'), 'half written')
    expire()
    await vi.waitFor(() =>
      expect(card()).toHaveTextContent('This plan expired while you were writing.'),
    )
    expect(screen.getByLabelText('Notes')).toHaveValue('half written')
    expect(screen.getByLabelText('Notes')).toHaveFocus()
    expect(cards()).toHaveLength(2)
    expect(cards()[0]).toBe(card())

    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(cards()).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()
  })

  it('does so for a form that comes back with the card', async () => {
    fakeApi({ 'GET /plans/101': [200, fixturePlan({ status: 'expired' })] })
    const first = show('/plans', capture)
    await userEvent.click(within(card()).getByRole('button', { name: 'Mark as taken' }))
    await userEvent.type(screen.getByLabelText('Notes'), 'half written')
    first.unmount()

    show('/plans', capture)
    expire()
    await vi.waitFor(() =>
      expect(card()).toHaveTextContent('This plan expired while you were writing.'),
    )
    expect(screen.getByLabelText('Notes')).toHaveValue('half written')
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(cards()).toHaveLength(1)
    expect(screen.getByRole('heading', { level: 1 })).toHaveFocus()
  })

  it('does so for the last card in the list', async () => {
    fakeApi({ 'GET /plans/101': [200, fixturePlan({ status: 'expired' })] })
    show('/plans', (c) => {
      client = c
      seedPlanQueries(c, { plans: [fixturePlan()] })
    })
    await userEvent.click(within(card()).getByRole('button', { name: 'Add a note' }))
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    expire()
    await vi.waitFor(() =>
      expect(card()).toHaveTextContent('This plan expired while you were writing.'),
    )
    expect(screen.getByLabelText('Notes')).toHaveValue('hm')
  })

  it('keeps it after a filter change that leaves the card in the list', async () => {
    fakeApi({ 'GET /plans/101': [200, fixturePlan({ status: 'expired' })] })
    show('/plans?status=all', capture)
    await userEvent.click(within(card()).getByRole('button', { name: 'Mark as taken' }))
    await userEvent.type(screen.getByLabelText('Notes'), 'half written')
    await userEvent.click(radio('Open'))
    expire()
    await vi.waitFor(() =>
      expect(card()).toHaveTextContent('This plan expired while you were writing.'),
    )
    expect(screen.getByLabelText('Notes')).toHaveValue('half written')
  })

  // Plan 101 is dismissed on a slow connection while a note is typed on plan 102.
  it.each([
    ['stays in the list', false],
    ['had already left it', true],
  ])('leaves the focus in another form when a card that %s goes', async (_, expired) => {
    let answer = () => {}
    fakeApi({
      'POST /plans/101/dismiss': () =>
        new Promise((done) => {
          answer = () => done([200, fixturePlan({ status: 'dismissed' })])
        }),
      'GET /plans/101': [200, fixturePlan({ status: 'expired' })],
      'GET /plans?status=armed&status=proposed&limit=100': [
        200,
        { plans: [fixtureShortPlan()], portfolio: fixturePortfolio() },
      ],
    })
    show('/plans', capture)
    await userEvent.click(within(card()).getByRole('button', { name: 'Dismiss' }))
    await userEvent.click(within(card()).getByRole('button', { name: 'Dismiss plan' }))
    if (expired) expire()
    const other = screen.getByRole('article', { name: /^Short/ })
    await userEvent.click(within(other).getByRole('button', { name: 'Add a note' }))
    await userEvent.type(screen.getByLabelText('Notes'), 'hm')
    await act(async () => answer())
    await vi.waitFor(() => expect(cards()).toHaveLength(1))
    expect(screen.getByLabelText('Notes')).toHaveFocus()
  })
})

describe('PlansScreen: trades to confirm', () => {
  const section = () => screen.queryByRole('region', { name: 'Trades to confirm' })
  const seeded =
    (matches = [match()], more = {}) =>
    (c: QueryClient) => {
      seedPlanQueries(c)
      seedMatches(c, matches, more)
    }

  it('lists what waits for an answer, and opens it', async () => {
    show('/plans', seeded([match(), updateMatch(), confirmedMatch({ plan_id: 104 })]))
    expect(within(section()!).getAllByRole('listitem')).toHaveLength(2)
    expect(section()).toHaveTextContent('Opened')
    await userEvent.click(
      within(section()!).getByRole('button', { name: 'Review: More fills for plan #103' }),
    )
    expect(useMatchReview.getState().match?.plan_id).toBe(103)
  })

  it('is not there with nothing to answer, or without an account', () => {
    const { unmount } = show('/plans', seeded([confirmedMatch()]))
    expect(section()).not.toBeInTheDocument()
    unmount()
    show()
    expect(section()).not.toBeInTheDocument()
  })

  it('says that the account is old', () => {
    show('/plans', seeded([match()], { account: connected({ last_sync_at: ago(3_600_000) }) }))
    expect(section()).toHaveTextContent(/last read .+ Newer fills may be missing/)
  })

  it('says that the trades could not be checked, with a retry', async () => {
    fakeApi({
      'GET /matches': [200, { matches: [match()], none: [], complete_to: null, stale: false }],
    })
    show('/plans', (c) => {
      seedPlanQueries(c)
      seedAccount(c)
      seedError(c, matchKeys.list, new ApiError(503, 'down'))
    })
    expect(screen.getByText('Your Bybit trades could not be checked.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('region', { name: 'Trades to confirm' })).toBeInTheDocument()
  })
})

describe('trades without a plan', () => {
  it('are listed closed, and open the dialog with nothing chosen', async () => {
    const trade = match({ plan_id: null, state: 'none', other_plans: [101] })
    show('/plans', (c) => {
      seedPlanQueries(c)
      seedMatches(c, [], { none: [trade] })
    })
    const summary = await screen.findByText('Trades without a plan (1)')
    expect(summary.closest('details')).not.toHaveAttribute('open')
    await userEvent.click(summary)
    await userEvent.click(screen.getByRole('button', { name: /^Choose a plan: Long BTCUSDT/ }))
    expect(useMatchReview.getState().match).toBe(trade)
    expect(screen.queryByRole('heading', { name: 'Trades to confirm' })).toBeNull()
  })
})
