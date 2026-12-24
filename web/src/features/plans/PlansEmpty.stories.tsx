import { PlansEmpty } from '@/features/plans/PlansEmpty'
import { resetStores } from '@/test/fixtures'
import { seedWhyNoPlans } from '@/test/planEmptyFixtures'
import { fixturePortfolio } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

function Empty(seed: Parameters<typeof seedWhyNoPlans>[1]) {
  return (
    <Providers path="/plans" seed={(c) => seedWhyNoPlans(c, seed)}>
      <div className="h-dvh">
        <PlansEmpty filter="open" portfolio={fixturePortfolio()} onShowOpen={() => {}} />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Plans/Empty',
  component: PlansEmpty,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const NotFollowing = meta.story({ render: () => <Empty followed={[]} /> })

export const LikelihoodTooHigh = meta.story({
  render: () => <Empty risk={{ min_relative_confidence: 0.35 }} />,
})

export const Waiting = meta.story({ render: () => <Empty /> })
