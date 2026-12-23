import { withFigure } from '@/test/calibrationFixtures'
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
  seedPlanQueries,
} from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

/** The inspector's width. */
function Frame({ plan, form }: { plan?: Plan; form?: boolean }) {
  return (
    <Providers seed={(c) => seedPlanQueries(c, plan ? { plans: [plan] } : { plans: [] })}>
      <div className="w-80 rounded-lg border bg-card p-2 text-card-foreground">
        {plan && form ? (
          <PlanCard variant="panel" plan={plan} initialAction="take" />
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
export const JournalForm = meta.story({ render: () => <Frame plan={fixturePlan()} form /> })
export const Thrust = meta.story({ render: () => <Frame plan={fixtureThrustPlan()} /> })
export const ThrustArmed = meta.story({ render: () => <Frame plan={fixtureArmedThrustPlan()} /> })
export const NotFound = meta.story({ render: () => <Frame /> })
export const Calibrated = meta.story({
  render: () => <Frame plan={withFigure(fixturePlan())} />,
})
