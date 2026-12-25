import type { QueryClient } from '@tanstack/react-query'

import { ContextCard } from '@/features/context/ContextCard'
import { ReleaseWarning } from '@/features/context/ReleaseWarning'
import { queryKeys } from '@/lib/queryKeys'
import type { Releases } from '@/lib/releases'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases, neverReadReleases, outOfDateReleases } from '@/test/releaseFixtures'
import preview from '../../../.storybook/preview'

const seeded = (data: Releases) => (client: QueryClient) =>
  void client.setQueryData(queryKeys.releases, data)

function unanswered(queryFn: () => Promise<never>) {
  return (client: QueryClient) => {
    client.removeQueries({ queryKey: queryKeys.releases })
    client.setQueryDefaults(queryKeys.releases, { queryFn })
  }
}

function Story({ seed }: { seed?: (client: QueryClient) => void }) {
  return (
    <Providers seed={seed}>
      <div className="max-w-80">
        <ContextCard />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Context/Card',
  component: ContextCard,
  beforeEach: resetStores,
})

export const Default = meta.story({ render: () => <Story /> })

export const DueSoon = meta.story({ render: () => <Story seed={seeded(dueSoonReleases)} /> })

export const OutOfDate = meta.story({ render: () => <Story seed={seeded(outOfDateReleases)} /> })

export const NeverRead = meta.story({ render: () => <Story seed={seeded(neverReadReleases)} /> })

export const Loading = meta.story({
  render: () => <Story seed={unanswered(() => new Promise<never>(() => {}))} />,
})

export const Failed = meta.story({
  name: 'Error',
  render: () => <Story seed={unanswered(() => Promise.reject(new Error('unreachable')))} />,
})

/** The line on a plan card and in the plan's details. */
export const Warning = meta.story({
  render: () => (
    <Providers seed={seeded(dueSoonReleases)}>
      <div className="max-w-80">
        <ReleaseWarning />
      </div>
    </Providers>
  ),
})
