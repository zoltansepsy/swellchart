import type { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeAll, beforeEach, describe, expect, it } from 'vitest'

import { HeaderNav, NavRail, TabBar } from '@/app/shell/ScreenNav'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { accountKeys } from '@/features/account/queries'
import { ApiError } from '@/lib/api'
import { connected, notConnected, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedError, seedPending } from '@/test/seed'
import { useUi } from '@/stores/ui'

// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(() => import('@/components/CommandPalette'))

beforeEach(() => {
  resetStores()
  useUi.setState({ paletteOpen: true })
})

const places = (
  <>
    <div data-testid="header">
      <HeaderNav />
    </div>
    <div data-testid="rail">
      <NavRail />
    </div>
    <div data-testid="tabs">
      <TabBar />
    </div>
  </>
)

function show(seed: (client: QueryClient) => void, children: ReactNode = places) {
  render(<Providers seed={seed}>{children}</Providers>)
}

const inside = (id: string) => within(screen.getByTestId(id)).queryByRole('link', { name: 'Bybit' })

describe('the Bybit screen in the navigation', () => {
  it('is in the header and the rail while an account is connected, never in the tab bar', () => {
    show((c) => seedAccount(c, { account: connected() }))
    expect(inside('header')).toHaveAttribute('href', '/account')
    expect(inside('rail')).toHaveAttribute('href', '/account')
    expect(inside('tabs')).not.toBeInTheDocument()
  })

  it.each<[string, (c: QueryClient) => void]>([
    ['not connected', (c) => seedAccount(c, { account: notConnected })],
    ['loading', (c) => seedPending(c, accountKeys.status)],
    ['failed', (c) => seedError(c, accountKeys.status, new ApiError(503, 'Down'))],
  ])('is nowhere when the account is %s', (_, seed) => {
    show(seed)
    for (const id of ['header', 'rail', 'tabs']) expect(inside(id)).not.toBeInTheDocument()
    expect(within(screen.getByTestId('header')).getByRole('link', { name: 'Plans' })).toBeVisible()
  })

  it.each([
    ['connected', connected(), 1],
    ['not connected', notConnected, 0],
  ] as const)('is in the command palette when %s', async (_, account, count) => {
    show((c) => seedAccount(c, { account }), <CommandPaletteHost />)
    await screen.findByRole('option', { name: 'Plans' })
    expect(screen.queryAllByRole('option', { name: 'Bybit' })).toHaveLength(count)
  })
})
