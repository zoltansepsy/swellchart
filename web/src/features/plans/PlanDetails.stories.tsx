import { ago, connected, seedAccount } from '@/test/accountFixtures'
import { withFigure } from '@/test/calibrationFixtures'
import type { Account } from '@/lib/account'
import type { Match } from '@/lib/matches'
import type { Plan } from '@/lib/plans'
import { PlanCard } from '@/features/plans/PlanCard'
import { PlanDetails } from '@/features/plans/PlanDetails'
import { resetStores } from '@/test/fixtures'
import {
  fixtureArmedThrustPlan,
  fixtureClosedPlan,
  fixtureExpiredPlan,
  fixturePlan,
  fixtureShortPlan,
  fixtureTakenPlan,
  fixtureThrustPlan,
  planPosition,
  seedPlanQueries,
} from '@/test/planFixtures'
import { seedMatches, updateMatch } from '@/test/matchFixtures'
import { flatWhenPlanned, seedTrend, seedTrendHistory } from '@/test/trendFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

/** The inspector's width. */
function Frame({
  plan,
  form,
  matches,
  account,
  trend,
}: {
  plan?: Plan
  form?: boolean
  matches?: Match[]
  account?: Account
  /** The trend filter's answers: up today, flat on the day the plan was made. */
  trend?: boolean
}) {
  return (
    <Providers
      seed={(c) => {
        seedPlanQueries(c, plan ? { plans: [plan] } : { plans: [] })
        if (account) seedAccount(c, { account, positions: [] })
        if (matches) seedMatches(c, matches)
        if (trend) {
          seedTrend(c)
          seedTrendHistory(c, flatWhenPlanned)
        }
      }}
    >
      <div className="w-80 rounded-lg border bg-card p-2 text-card-foreground">
        {plan && form ? (
          <PlanCard variant="panel" plan={plan} />
        ) : (
          <PlanDetails id={plan ? String(plan.id) : 'plan-1'} />
        )}
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Plans/Details',
  component: PlanDetails,
  args: { id: '101' },
  beforeEach: resetStores,
})

export const Default = meta.story({ render: () => <Frame plan={fixturePlan()} /> })
export const Short = meta.story({ render: () => <Frame plan={fixtureShortPlan()} /> })
export const Taken = meta.story({ render: () => <Frame plan={fixtureTakenPlan()} /> })
export const Closed = meta.story({ render: () => <Frame plan={fixtureClosedPlan()} /> })
export const Expired = meta.story({ render: () => <Frame plan={fixtureExpiredPlan()} /> })
/** An ended plan keeps what was said when it was made, without an alarm. */
export const EndedWithWarnings = meta.story({
  render: () => <Frame plan={fixtureExpiredPlan({ warnings: fixtureShortPlan().warnings })} />,
})
export const JournalForm = meta.story({
  render: () => <Frame plan={fixturePlan()} form />,
  play: async ({ canvas, userEvent }) => {
    await userEvent.click(await canvas.findByRole('button', { name: 'Mark as taken' }))
  },
})
export const Thrust = meta.story({ render: () => <Frame plan={fixtureThrustPlan()} /> })
export const ThrustArmed = meta.story({ render: () => <Frame plan={fixtureArmedThrustPlan()} /> })
export const NotFound = meta.story({ render: () => <Frame /> })
export const Calibrated = meta.story({
  render: () => <Frame plan={withFigure(fixturePlan())} />,
})

/** A long plan against the trend filter, with today's size limit by its size. */
export const AgainstTrendFilter = meta.story({
  render: () => <Frame plan={fixturePlan()} trend />,
})

/** A taken plan with more Bybit fills than its match holds. */
export const Matched = meta.story({
  render: () => {
    const taken = fixtureTakenPlan()
    const [first, ...rest] = taken.journal
    return (
      <Frame
        plan={{ ...taken, journal: [{ ...first!, from_fills: true }, ...rest] }}
        matches={[updateMatch()]}
      />
    )
  },
})

export const TakenWithPosition = meta.story({
  render: () => (
    <Frame plan={fixtureTakenPlan({ position: planPosition() })} account={connected()} />
  ),
})

/** Everything that can differ from the plan, worst first. */
export const PositionWarnings = meta.story({
  render: () => (
    <Frame
      account={connected({ margin_mode: 'cross' })}
      plan={fixtureTakenPlan({
        position: planPosition({
          stop: null,
          stop_covers_all: false,
          auto_add_margin: true,
          risk_usd: null,
          risk_basis: 'unlimited',
        }),
        warnings: [
          { code: 'counter_trend', message: 'The plan is against the higher timeframe.' },
          {
            code: 'account_not_isolated',
            message:
              'Your Bybit account uses cross margin, not isolated: a loss on this trade could take more than its margin.',
          },
          { code: 'position_no_stop', message: 'There is no stop on your BTCUSDT position.' },
          {
            code: 'position_size_risks_more',
            message:
              "At its size your BTCUSDT position risks $390 to the plan's stop, more than the plan's $100.",
          },
          {
            code: 'position_auto_margin',
            message:
              'Auto-add margin is on for your BTCUSDT position: Bybit can add to its margin from your balance.',
          },
        ],
      })}
    />
  ),
})

export const OldPosition = meta.story({
  render: () => (
    <Frame
      account={connected({ status: 'failing', stale: true })}
      plan={fixtureTakenPlan({
        position: planPosition({ old: true, read_at: ago(3 * 3600_000), shared_with: [12] }),
        warnings: [
          { code: 'position_no_stop', message: 'There is no stop on your BTCUSDT position.' },
        ],
      })}
    />
  ),
})
