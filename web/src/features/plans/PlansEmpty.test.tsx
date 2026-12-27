import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { summaryKeys } from '@/features/mtf/summary'
import { PlansEmpty } from '@/features/plans/PlansEmpty'
import type { PlanFilter } from '@/features/plans/filters'
import { settingsKeys } from '@/features/settings/queries'
import { analysisSummaryPath } from '@/lib/analysis'
import { queryKeys } from '@/lib/queryKeys'
import { fakeApi, type FakeCall, type FakeResponse } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { seedWhyNoPlans, summaryWithBest } from '@/test/planEmptyFixtures'
import { fixturePortfolio } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { analysisDefaults } from '@/test/settingsFixtures'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function show(seed?: Parameters<typeof seedWhyNoPlans>[1], filter: PlanFilter = 'open') {
  render(
    <Providers seed={seed && ((c) => seedWhyNoPlans(c, seed))}>
      <PlansEmpty filter={filter} portfolio={fixturePortfolio()} onShowOpen={() => {}} />
    </Providers>,
  )
}

const expectState = (title: string, text: string, link: string, href: string) => {
  expect(screen.getByRole('heading', { name: title })).toBeInTheDocument()
  expect(screen.getByText(text)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: link })).toHaveAttribute('href', href)
}

describe('the empty Open view', () => {
  it('names both steps without equity: the figure, and a market to follow', () => {
    render(
      <Providers>
        <PlansEmpty
          filter="open"
          portfolio={{ ...fixturePortfolio(), equity_usd: null }}
          onShowOpen={() => {}}
        />
      </Providers>,
    )
    expectState(
      'How much money is in your trading account?',
      'The app sizes each plan so that a stop costs only what you allow. It needs your account size for that. Plans are made only for members who follow BTCUSDT on Binance spot or the Bybit perpetual.',
      'Enter it in Settings',
      '/settings/risk',
    )
  })

  it('says when no market with plans is followed', () => {
    show({ followed: [] })
    expectState(
      'You don’t follow a market that gets trade plans',
      'Plans are made for the Bybit BTCUSDT perpetual, from the wave counts on Binance spot. Follow either one to get them.',
      'Followed instruments',
      '/settings/instruments',
    )
  })

  it('says when the minimum is above every count, rounding the best one down', () => {
    show({ risk: { min_relative_confidence: 0.085 }, best: 0.08499 })
    expectState(
      'Your filter lets nothing through',
      'You ask for a share of the ranking of at least 8.5%. The highest current count has 8.4%. Up to 20 counts of one candle length share 100%, so few have more than 15%.',
      'Change the filter',
      '/settings/filters',
    )
  })

  it('lists the filters while waiting', () => {
    show({})
    expectState(
      'No trade plans right now',
      'A plan appears when a BTC wave count offers a trade that passes your filters: a share of the ranking of at least 5%, a first target at least 2× as far as the stop after costs, and no more than 50% of the next longer candles’ ranking pointing the other way. Few do, so weeks can pass without a plan. Doing nothing is a normal result.',
      'See your filters',
      '/settings/filters',
    )
  })

  it('leaves the opposing limit out with counter-trend plans on', () => {
    show({ risk: { propose_counter_trend: true } })
    expect(screen.getByText(/passes your filters/)).toHaveTextContent(
      'a share of the ranking of at least 5% and a first target at least 2× as far as the stop after costs. Few do',
    )
  })

  const HIGH = { min_relative_confidence: 0.35 }
  const SUMMARY = `GET ${analysisSummaryPath(analysisDefaults.data.wave_series_btc, { asOf: null, focus: null, focusTf: null })}`
  const summaryCalls = (calls: FakeCall[]) =>
    calls.filter((c) => c.path.startsWith('/analysis/summary'))
  const forever = () => new Promise<never>(() => {})
  /** The API client awaits the session first: a request is not made at once. */
  const settle = () => act(() => new Promise((r) => setTimeout(r, 50)))

  /** As `seedWhyNoPlans`, with the given query left to the fake API. */
  function showAsking(without: readonly unknown[][], seed: Parameters<typeof seedWhyNoPlans>[1]) {
    render(
      <Providers
        seed={(c) => {
          seedWhyNoPlans(c, seed)
          for (const queryKey of without) c.removeQueries({ queryKey })
        }}
      >
        <PlansEmpty filter="open" portfolio={fixturePortfolio()} onShowOpen={() => {}} />
      </Providers>,
    )
  }
  const summaryKey = summaryKeys.live(analysisDefaults.data.wave_series_btc, null, null)

  const expectGeneral = () =>
    expectState(
      'No trade plans right now',
      'A plan appears when a count offers a trade that passes your filters. Few do, so weeks can pass. Doing nothing is a normal result.',
      'See your filters',
      '/settings/filters',
    )

  it('shows only the title while the settings are read', async () => {
    fakeApi({
      'GET /settings': forever,
      'GET /analysis-settings': forever,
      'GET /watchlist': forever,
    })
    show()
    await settle()
    expect(screen.getByRole('heading', { name: 'No trade plans right now' })).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
    expect(screen.queryByText(/Plans appear|A plan appears/)).not.toBeInTheDocument()
  })

  it.each([
    ['settings', 'GET /settings', settingsKeys.mine],
    ['shared settings', 'GET /analysis-settings', settingsKeys.analysis],
    ['followed list', 'GET /watchlist', queryKeys.watchlist],
  ])('shows only the title while the %s alone is read', async (_, request, queryKey) => {
    const calls = fakeApi({ [request]: forever })
    showAsking([[...queryKey]], {})
    await settle()
    expect(calls.map((c) => `${c.method} ${c.path}`)).toEqual([request])
    expect(screen.getByRole('heading', { name: 'No trade plans right now' })).toBeInTheDocument()
    expect(screen.queryByRole('link')).not.toBeInTheDocument()
  })

  it('says to follow only when it cannot tell whether a market is followed', async () => {
    fakeApi({ 'GET /watchlist': [500] })
    showAsking([[...queryKeys.watchlist]], {})
    expect(await screen.findByText(/Follow BTCUSDT on Binance spot/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Followed instruments' })).toBeInTheDocument()
  })

  it('tells a member who follows nothing about following when the settings fail', async () => {
    const calls = fakeApi({ 'GET /settings': [500] })
    showAsking([[...settingsKeys.mine]], { risk: HIGH })
    expect(await screen.findByRole('link', { name: 'See your filters' })).toBeInTheDocument()
    expectGeneral()
    await settle()
    expect(summaryCalls(calls)).toEqual([])
  })

  it('does not ask for the counts when the best one always passes', async () => {
    const calls = fakeApi({})
    showAsking([[...summaryKey]], {})
    await settle()
    expect(screen.getByText(/A plan appears when/)).toBeInTheDocument()
    expect(summaryCalls(calls)).toEqual([])
  })

  it('does not ask for the counts for a member who follows no such market', async () => {
    const calls = fakeApi({})
    showAsking([[...summaryKey]], { risk: HIGH, followed: [] })
    await settle()
    expect(summaryCalls(calls)).toEqual([])
  })

  it('keeps the general text until the counts are here', async () => {
    let answer!: (r: FakeResponse) => void
    fakeApi({ [SUMMARY]: () => new Promise<FakeResponse>((r) => (answer = r)) })
    showAsking([[...summaryKey]], { risk: HIGH })
    await settle()
    expectGeneral()
    await act(async () => answer([200, summaryWithBest(0.084)]))
    expect(
      await screen.findByRole('heading', {
        name: 'Your filter lets nothing through',
      }),
    ).toBeInTheDocument()
  })

  it('keeps the general text when the counts fail', async () => {
    const calls = fakeApi({ [SUMMARY]: [500] })
    showAsking([[...summaryKey]], { risk: HIGH })
    await settle()
    expect(summaryCalls(calls)).toHaveLength(1)
    expectGeneral()
  })

  it('asks for nothing on another filter', async () => {
    const calls = fakeApi({})
    show(undefined, 'closed')
    await settle()
    expect(screen.getByRole('heading', { name: 'No closed plans' })).toBeInTheDocument()
    expect(calls).toEqual([])
  })
})
