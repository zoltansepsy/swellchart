import { Outlet } from 'react-router'

import { GapsScreen } from '@/features/gaps/GapsScreen'
import { gapKeys } from '@/features/gaps/api'
import { DEFAULT_LEDGER, ledgerQuery } from '@/features/gaps/ledger/model'
import { useLedger } from '@/features/gaps/ledger/store'
import { ApiError } from '@/lib/api'
import { resetStores, withDelay } from '@/test/fixtures'
import { seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { seedError, seedPending } from '@/test/seed'
import { useUi } from '@/stores/ui'
import { queryKeys } from '@/lib/queryKeys'
import type { GapPage } from '@/lib/gaps'
import preview from '../../../.storybook/preview'
import type { LedgerFilters } from '@/features/gaps/ledger/model'
import type { QueryClient } from '@tanstack/react-query'

const screens = [{ path: 'gaps', element: <GapsScreen /> }]

function Screen({ path = '/gaps', seed }: { path?: string; seed?: (c: QueryClient) => void }) {
  return (
    <div className="h-dvh">
      <Providers path={path} screens={screens} seed={seed ?? ((c) => seedGapQueries(c))}>
        <Outlet />
      </Providers>
    </div>
  )
}

const meta = preview.meta({
  title: 'Gaps/Screen',
  component: GapsScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useLedger.setState(useLedger.getInitialState(), true)
  },
})

export const Ledger = meta.story({ render: () => <Screen /> })

const FVG_FILTERS: LedgerFilters = { ...DEFAULT_LEDGER, kind: 'fvg', status: 'all' }
export const LedgerFvgs = meta.story({
  beforeEach: () => {
    useLedger.setState({ kind: 'fvg', status: 'all' })
  },
  render: () => <Screen seed={(c) => seedGapQueries(c, { filters: FVG_FILTERS })} />,
})

export const LedgerSelected = meta.story({
  beforeEach: () => {
    useUi.setState({ selection: { kind: 'gap', id: '23' }, inspectorOpen: true })
  },
  render: () => <Screen />,
})

/** Five markets whose data arrives late: said once, with the time of their prices. */
const LATE_MARKETS = ['BTC', 'ES', 'NQ', 'GC', 'CL'].map((s) => `${s}@cme-continuous`)
export const LedgerLate = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedGapQueries(c)
        c.setQueryData(queryKeys.instruments, withDelay(LATE_MARKETS))
        c.setQueryData<GapPage>(gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false)), (page) => ({
          ...page!,
          prices: LATE_MARKETS.map((instrument) => ({
            instrument,
            price: 97_000,
            price_at: '2026-12-21T06:05:00Z',
            basis: null,
          })),
        }))
      }}
    />
  ),
})

export const Statistics = meta.story({
  render: () => <Screen path="/gaps?tab=stats" />,
})

export const Loading = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedGapQueries(c)
        seedPending(c, gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false)))
      }}
    />
  ),
})

export const Empty = meta.story({
  render: () => <Screen seed={(c) => seedGapQueries(c, { gaps: [] })} />,
})

export const Error = meta.story({
  render: () => (
    <Screen
      seed={(c) => {
        seedGapQueries(c)
        seedError(
          c,
          gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false)),
          new ApiError(501, 'Not built yet: arrives with M2'),
        )
      }}
    />
  ),
})
