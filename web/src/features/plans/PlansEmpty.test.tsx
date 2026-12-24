import { render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { PlansEmpty } from '@/features/plans/PlansEmpty'
import type { PlanFilter } from '@/features/plans/filters'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { seedWhyNoPlans } from '@/test/planEmptyFixtures'
import { fixturePortfolio } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'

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
      'Your minimum likelihood is above every current count',
      'You ask for at least 8.5%. The highest current count has 8.4%. Up to 20 counts on a timeframe share 100%, so few have more than 15%.',
      'Settings › Plan filters',
      '/settings/filters',
    )
  })

  it('lists the filters while waiting', () => {
    show({})
    expectState(
      'No trade plans yet',
      'A plan appears when a BTC wave count offers a trade that passes your filters: at least 5% relative likelihood, a first target at least 2× as far as the stop after costs, and no more than 50% of the next higher timeframe’s likelihood pointing the other way. Few do, so weeks can pass without a plan.',
      'Settings › Plan filters',
      '/settings/filters',
    )
  })

  it('leaves the opposing limit out with counter-trend plans on', () => {
    show({ risk: { propose_counter_trend: true } })
    expect(screen.getByText(/passes your filters/)).toHaveTextContent(
      'at least 5% relative likelihood and a first target at least 2× as far as the stop after costs. Few do',
    )
  })

  it('keeps the general text when a request fails', async () => {
    const calls = fakeApi({
      'GET /settings': [500],
      'GET /analysis-settings': [500],
      'GET /watchlist': [500],
    })
    show()
    await vi.waitFor(() => expect(calls).toHaveLength(3))
    expectState(
      'No trade plans yet',
      'Plans appear when a wave count on the BTC spot series sets up a trade that passes your filters. Follow BTCUSDT on Binance spot or the Bybit perpetual to get them.',
      'Followed instruments',
      '/settings/instruments',
    )
  })

  it('asks for nothing on another filter', () => {
    const calls = fakeApi({})
    show(undefined, 'closed')
    expect(screen.getByRole('heading', { name: 'No closed plans' })).toBeInTheDocument()
    expect(calls).toEqual([])
  })
})
