import { PlanListPanel } from '@/features/plans/PlanListPanel'
import type { Plan } from '@/lib/plans'
import { resetStores } from '@/test/fixtures'
import {
  fixturePlan,
  fixturePortfolio,
  fixtureThrustPlan,
  seedPlanQueries,
} from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

function Panel({ empty, plans }: { empty?: boolean; plans?: Plan[] }) {
  return (
    <Providers
      seed={(c) =>
        seedPlanQueries(
          c,
          empty ? { plans: [], portfolio: fixturePortfolio() } : plans && { plans },
        )
      }
    >
      <div className="h-72 overflow-auto border-t bg-card">
        <PlanListPanel />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Plans/Drawer',
  component: PlanListPanel,
  tags: ['desktop-only'],
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Default = meta.story({ render: () => <Panel /> })
export const Empty = meta.story({ render: () => <Panel empty /> })
export const Thrust = meta.story({
  render: () => <Panel plans={[fixtureThrustPlan(), fixturePlan()]} />,
})
