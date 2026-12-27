import { render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { PlanSizeHint } from '@/features/trend/PlanSizeHint'
import { PlanWarnings } from '@/features/plans/PlanWarnings'
import type { Plan } from '@/lib/plans'
import type { TrendFilter, TrendHistory } from '@/lib/trendFilter'
import { fakeApi } from '@/test/fakeApi'
import { fixturePlan, fixtureShortPlan } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { flatWhenPlanned, seedTrend, seedTrendHistory, trendStates } from '@/test/trendFixtures'

afterEach(() => vi.unstubAllGlobals())

const ETH = { analysis_instrument: 'ETHUSDT@binance-spot' }

function show(plan: Plan, { state = trendStates.up, history = flatWhenPlanned }: Seed = {}) {
  return render(
    <Providers
      seed={(c) => {
        seedTrend(c, state)
        seedTrendHistory(c, history)
      }}
    >
      <PlanWarnings plan={plan} />
      <PlanSizeHint plan={plan} />
    </Providers>,
  )
}
interface Seed {
  state?: TrendFilter
  history?: TrendHistory
}

const line = () => screen.queryByText('Against the trend filter.')
const hint = () => screen.queryByText(/Trend filter size limit now/)

describe('the trend filter warning', () => {
  it('warns on a long plan made on a day the filter is flat, without saying what it showed', () => {
    show(fixturePlan())
    expect(line()!.parentElement).toHaveTextContent(
      'Against the trend filter. It is flat for the day this plan was made, which means stand aside on the long side. The plan and its size are unchanged.',
    )
  })

  it.each(['proposed', 'armed', 'taken'] as const)('shows on a %s plan', (status) => {
    show(fixturePlan({ status }))
    expect(line()).toBeInTheDocument()
  })

  it.each(['dismissed', 'expired', 'closed'] as const)('says nothing on a %s plan', (status) => {
    show(fixturePlan({ status }))
    expect(line()).not.toBeInTheDocument()
  })

  it.each([
    ['the filter was up', fixturePlan({ as_of: '2026-12-23T01:00:00Z' })],
    ['the plan is a short', fixtureShortPlan()],
    ['the day is not in the history', fixturePlan({ as_of: '2026-11-01T00:00:00Z' })],
    ['the market is not Bitcoin', fixturePlan(ETH)],
  ])('says nothing when %s', (_, plan) => {
    show(plan)
    expect(line()).not.toBeInTheDocument()
  })
})

describe('PlanSizeHint', () => {
  const plan = fixturePlan()
  const sized = {
    ...plan,
    sizing: { ...plan.sizing, notional_usd: 11_800, equity_usd: 10_000 },
  }

  it('shows the limit of today next to the plan’s share of the equity', () => {
    show(sized)
    expect(hint()).toHaveTextContent('Trend filter size limit now: 62% of equity (this plan: 118%)')
  })

  it('shows on an armed plan, and leaves the share out without equity', () => {
    show({ ...sized, status: 'armed', sizing: { ...sized.sizing, equity_usd: 0 } })
    expect(hint()!.textContent).toBe('Trend filter size limit now: 62% of equity')
  })

  it.each([
    ['the plan is taken', { ...sized, status: 'taken' as const }, {}],
    ['the plan is a short', fixtureShortPlan(), {}],
    ['the market is not Bitcoin', { ...sized, ...ETH }, {}],
    ['the state is out of date', sized, { state: trendStates.stale }],
    ['there is no state yet', sized, { state: trendStates.notReady }],
  ] as const)('shows nothing when %s', (_, p, seed) => {
    show(p, seed)
    expect(hint()).not.toBeInTheDocument()
  })

  it('shows nothing after a failed refresh', async () => {
    const calls = fakeApi({ 'GET /trend-filter': [500, { detail: 'down' }] })
    render(
      <Providers
        seed={(c) => c.setQueryData(['trend-filter', 'state'], trendStates.up, { updatedAt: 0 })}
      >
        <PlanSizeHint plan={sized} />
      </Providers>,
    )
    await vi.waitFor(() => expect(calls).toHaveLength(1))
    await vi.waitFor(() => expect(hint()).not.toBeInTheDocument())
  })
})
