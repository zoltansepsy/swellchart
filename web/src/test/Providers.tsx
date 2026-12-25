import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState, type ReactNode } from 'react'
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router'

import { TooltipProvider } from '@/components/ui/tooltip'
import { accountKeys } from '@/features/account/queries'
import { ApiError } from '@/lib/api'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import { notSetUp } from '@/test/accountFixtures'
import { instruments as fixtureInstruments, member } from '@/test/fixtures'
import { quietMarketContext } from '@/test/marketContextFixtures'
import { quietReleases } from '@/test/releaseFixtures'

interface ProvidersProps {
  /** Seeded instruments, or a state for the watchlist to show. Default: the fixtures. */
  instruments?: Instrument[] | 'loading' | 'error'
  /** Where the memory router starts. */
  path?: string
  /** Screens as children of `children` (which must render an Outlet). */
  screens?: RouteObject[]
  /** Seeds more queries after the defaults, e.g. a screen's own data. */
  seed?: (client: QueryClient) => void
  children: ReactNode
}

function createClient(
  instruments: ProvidersProps['instruments'],
  seed?: ProvidersProps['seed'],
): QueryClient {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  client.setQueryData(queryKeys.me, member)
  // No Bybit account, so no story or test asks for one unless it seeds its own.
  client.setQueryData(accountKeys.status, notSetUp)
  // No release is near, so no story or test asks for the calendar unless it seeds its own.
  client.setQueryData(queryKeys.releases, quietReleases)
  client.setQueryData(queryKeys.marketContext, quietMarketContext)
  if (instruments === 'loading') {
    // A fetch that never ends: the hook's own fetch joins it and stays pending.
    void client.prefetchQuery({
      queryKey: queryKeys.instruments,
      queryFn: () => new Promise<never>(() => {}),
    })
  } else if (instruments === 'error') {
    client
      .getQueryCache()
      .build(client, { queryKey: queryKeys.instruments })
      .setState({
        status: 'error',
        error: new ApiError(501, 'Not built yet: arrives with M1'),
        errorUpdateCount: 1,
        errorUpdatedAt: Date.now(),
        fetchStatus: 'idle',
      })
    client.setQueryDefaults(queryKeys.instruments, { retryOnMount: false })
  } else {
    client.setQueryData(queryKeys.instruments, instruments ?? fixtureInstruments)
  }
  seed?.(client)
  return client
}

/** Query client (seeded), memory router and tooltips: what the shell needs, for stories and tests. */
export function Providers({
  instruments,
  path = '/chart',
  screens,
  seed,
  children,
}: ProvidersProps) {
  const [client] = useState(() => createClient(instruments, seed))
  const [router] = useState(() =>
    createMemoryRouter(
      screens
        ? [{ path: '/', element: children, children: screens }]
        : [{ path: '*', element: children }],
      { initialEntries: [path] },
    ),
  )
  return (
    <QueryClientProvider client={client}>
      <TooltipProvider>
        <RouterProvider router={router} />
      </TooltipProvider>
    </QueryClientProvider>
  )
}
