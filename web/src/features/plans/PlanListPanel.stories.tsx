import { PlanListPanel } from '@/features/plans/PlanListPanel'
import { resetStores } from '@/test/fixtures'
import { fixturePortfolio, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

function Panel({ empty }: { empty?: boolean }) {
  return (
    <Providers
      seed={(c) =>
        seedPlanQueries(c, empty ? { plans: [], portfolio: fixturePortfolio() } : undefined)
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
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Default = meta.story({ render: () => <Panel /> })
export const Empty = meta.story({ render: () => <Panel empty /> })
