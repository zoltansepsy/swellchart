import { TrendBadge } from '@/features/trend/TrendBadge'
import type { TrendFilter } from '@/lib/trendFilter'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedTrend, trendStates } from '@/test/trendFixtures'
import preview from '../../../.storybook/preview'

function Screen({ data }: { data: TrendFilter }) {
  return (
    <Providers seed={(c) => seedTrend(c, data)}>
      <div className="flex p-4">
        <TrendBadge />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Trend filter/Badge',
  component: TrendBadge,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Up = meta.story({ render: () => <Screen data={trendStates.up} /> })
export const Half = meta.story({ render: () => <Screen data={trendStates.half} /> })
export const Flat = meta.story({ render: () => <Screen data={trendStates.flat} /> })
export const Stale = meta.story({ render: () => <Screen data={trendStates.stale} /> })
export const NotReady = meta.story({ render: () => <Screen data={trendStates.notReady} /> })
/** The visual test opens the popover. */
export const Open = meta.story({ render: () => <Screen data={trendStates.up} /> })
