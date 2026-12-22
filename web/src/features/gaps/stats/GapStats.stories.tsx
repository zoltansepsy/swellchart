import type { QueryClient } from '@tanstack/react-query'

import { gapKeys } from '@/features/gaps/api'
import { populationsFor, statsQuery, type Split } from '@/features/gaps/stats/model'
import { gapMarketsFor } from '@/features/gaps/settings'
import { GapStatsTab } from '@/features/gaps/stats/GapStatsTab'
import { ApiError } from '@/lib/api'
import { instruments, resetStores } from '@/test/fixtures'
import { fixtureStats, seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { seedError } from '@/test/seed'
import { analysisDefaults } from '@/test/settingsFixtures'
import preview from '../../../../.storybook/preview'

const markets = gapMarketsFor(instruments, analysisDefaults)
const key = (split: Split) =>
  gapKeys.stats(
    statsQuery('BTC@cme-continuous', populationsFor('BTC@cme-continuous', markets)[0]!, split),
  )

function Tab({ seed, path }: { seed?: (c: QueryClient) => void; path?: string }) {
  return (
    <Providers
      path={path}
      seed={(c) => {
        seedGapQueries(c)
        seed?.(c)
      }}
    >
      <div className="h-dvh overflow-auto">
        <GapStatsTab />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Gaps/Stats',
  component: GapStatsTab,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Default = meta.story({ render: () => <Tab /> })

export const SplitByDirection = meta.story({
  render: () => (
    <Tab
      path="/gaps?tab=stats&split=direction"
      seed={(c) => c.setQueryData(key('direction'), fixtureStats('direction'))}
    />
  ),
})

export const SplitBySize = meta.story({
  render: () => (
    <Tab
      path="/gaps?tab=stats&split=size"
      seed={(c) => c.setQueryData(key('size'), fixtureStats('size'))}
    />
  ),
})

/** The seed list check sits under the curves; the screenshot scrolls to it. */
export const Reconciliation = meta.story({ render: () => <Tab /> })

export const Empty = meta.story({
  render: () => (
    <Tab seed={(c) => c.setQueryData(key('none'), { ...fixtureStats('none'), groups: [] })} />
  ),
})

export const Error = meta.story({
  render: () => (
    <Tab
      seed={(c) => seedError(c, key('none'), new ApiError(501, 'Not built yet: arrives with M2'))}
    />
  ),
})
