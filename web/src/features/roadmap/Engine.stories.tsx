import type { QueryClient } from '@tanstack/react-query'
import type { ReactNode } from 'react'

import { agreementKey, zoneKey } from '@/features/roadmap/engineApi'
import { EngineView } from '@/features/roadmap/EngineView'
import { ZoneResult } from '@/features/roadmap/ZoneMeasure'
import { ApiError } from '@/lib/api'
import type { Agreement } from '@/lib/roadMaps'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import {
  agreements,
  measures,
  roadMaps,
  seedAgreement,
  seedZone,
  stageZone,
} from '@/test/roadMapFixtures'
import preview from '../../../.storybook/preview'

const map = roadMaps.waiting

function Panel({ seed, children }: { seed: (client: QueryClient) => void; children?: ReactNode }) {
  return (
    <Providers seed={seed}>
      <div className="max-w-sm p-4">
        {children ?? <EngineView map={map} active={map.active!} />}
      </div>
    </Providers>
  )
}

const withFound = (found: Agreement) => () => <Panel seed={(c) => seedAgreement(c, map, found)} />

/** A query that failed and does not try again. */
const failed = (key: readonly unknown[]) => (c: QueryClient) => {
  c.getQueryCache()
    .build(c, { queryKey: key })
    .setState({
      status: 'error',
      error: new ApiError(500, 'Something went wrong'),
      errorUpdateCount: 1,
      errorUpdatedAt: Date.now(),
      fetchStatus: 'idle',
    })
  c.setQueryDefaults(key, { retryOnMount: false })
}

const pending = (key: readonly unknown[]) => (c: QueryClient) => {
  void c.prefetchQuery({ queryKey: key, queryFn: () => new Promise<never>(() => {}) })
}

const meta = preview.meta({
  title: 'Road maps/Engine',
  component: EngineView,
  args: { map, active: map.active! },
  beforeEach: resetStores,
})

export const Agreeing = meta.story({ render: withFound(agreements.agreeing) })

export const Disagreeing = meta.story({ render: withFound(agreements.disagreeing) })

export const NoCounts = meta.story({ render: withFound(agreements.noCounts) })

export const NotAnalysed = meta.story({ render: withFound(agreements.notAnalysed) })

export const Loading = meta.story({
  render: () => <Panel seed={pending(agreementKey(map, map.active!))} />,
})

export const Failed = meta.story({
  name: 'Error',
  render: () => <Panel seed={failed(agreementKey(map, map.active!))} />,
})

const zone = (seed: (client: QueryClient) => void) => () => (
  <Panel seed={seed}>
    <ZoneResult zone={stageZone} />
  </Panel>
)

export const ZoneLevels = meta.story({
  render: zone((c) => seedZone(c, stageZone, measures.levels)),
})

export const NothingInZone = meta.story({
  render: zone((c) => seedZone(c, stageZone, measures.nothing)),
})

export const ZoneLoading = meta.story({ render: zone(pending(zoneKey(stageZone))) })

export const ZoneError = meta.story({ render: zone(failed(zoneKey(stageZone))) })
