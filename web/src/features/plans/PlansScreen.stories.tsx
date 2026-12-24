import type { QueryClient } from '@tanstack/react-query'

import { planKeys } from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import { PlansScreen } from '@/features/plans/PlansScreen'
import { ApiError } from '@/lib/api'
import { figures, notConnected, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { closedMatch, match, seedMatches } from '@/test/matchFixtures'
import {
  fixturePlan,
  fixturePortfolio,
  fixtureShortPlan,
  fixtureTakenPlan,
  GUARD_PORTFOLIO,
  seedPlanQueries,
} from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { seedError, seedPending } from '@/test/seed'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const PLANS = () => [fixturePlan(), fixtureShortPlan(), fixtureTakenPlan()]
const openKey = planKeys.list(planListQuery('open'))

function Screen({ seed, path = '/plans' }: { seed: (c: QueryClient) => void; path?: string }) {
  return (
    <Providers path={path} seed={seed}>
      <div className="h-dvh">
        <PlansScreen />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Plans/Screen',
  component: PlansScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
  },
})

export const Default = meta.story({
  render: () => <Screen seed={(c) => seedPlanQueries(c, { plans: PLANS() })} />,
})

export const GuardWarning = meta.story({
  render: () => (
    <Screen seed={(c) => seedPlanQueries(c, { plans: PLANS(), portfolio: GUARD_PORTFOLIO })} />
  ),
})

export const ToConfirm = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedPlanQueries(c, { plans: PLANS() })
        seedMatches(c, [match(), closedMatch()])
      }}
    />
  ),
})

export const NoEquity = meta.story({
  render: () => (
    <Screen
      seed={(c) =>
        seedPlanQueries(c, {
          plans: [],
          portfolio: fixturePortfolio({ equity_usd: null, risk_usd: 0, risk_pct: null }),
        })
      }
    />
  ),
})

/** A position without a full stop: the plans' and positions' loss has no fixed limit. */
export const Unlimited = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedPlanQueries(c, {
          plans: PLANS(),
          portfolio: fixturePortfolio({
            total_risk_usd: null,
            positions_risk_usd: null,
            total_risk_pct: null,
            unlimited: true,
            positions: [
              {
                symbol: 'ETHUSDT',
                instrument: null,
                position_idx: 0,
                side: 'long',
                qty: 1.5,
                risk_usd: null,
                basis: 'unlimited',
              },
            ],
            warning: 'The loss on ETHUSDT has no fixed limit: no stop closes the whole position',
          }),
        })
      }}
    />
  ),
})

export const NoBybitEquity = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedPlanQueries(c, {
          plans: [],
          portfolio: fixturePortfolio({
            equity_usd: null,
            risk_usd: 0,
            risk_pct: null,
            equity_source: 'bybit',
          }),
        })
        seedAccount(c, {
          account: {
            ...notConnected,
            figures: figures({
              equity_source: 'bybit',
              equity_usd: null,
              equity_problem: 'not_connected',
              equity_message:
                'Equity comes from your Bybit account, and none is connected. Connect it or switch to your own figure in Settings.',
              bybit_equity_usd: null,
              bybit_equity_read_at: null,
            }),
          },
          positions: null,
          fills: null,
        })
      }}
    />
  ),
})

export const Empty = meta.story({
  render: () => (
    <Screen seed={(c) => seedPlanQueries(c, { plans: [], portfolio: fixturePortfolio() })} />
  ),
})

export const FilteredEmpty = meta.story({
  render: () => (
    <Screen
      path="/plans?status=closed"
      seed={(c) => seedPlanQueries(c, { plans: [fixturePlan()] })}
    />
  ),
})

export const AllStatuses = meta.story({
  render: () => <Screen path="/plans?status=all" seed={(c) => seedPlanQueries(c)} />,
})

export const Loading = meta.story({
  render: () => <Screen seed={(c) => seedPending(c, openKey)} />,
})

export const Error = meta.story({
  render: () => (
    <Screen
      seed={(c) => seedError(c, openKey, new ApiError(500, 'The plan store did not answer'))}
    />
  ),
})
