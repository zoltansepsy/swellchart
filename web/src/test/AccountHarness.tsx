import type { QueryClient } from '@tanstack/react-query'
import { Outlet } from 'react-router'

import { AccountScreen } from '@/features/account/AccountScreen'
import type { Me } from '@/features/auth/me'
import { queryKeys } from '@/lib/queryKeys'
import { seedAccount, type SeedAccount } from '@/test/accountFixtures'
import { admin, trader } from '@/test/settingsFixtures'
import { Providers } from '@/test/Providers'

interface AccountHarnessProps {
  role?: Me['role']
  account?: () => SeedAccount
  /** Replaces or adds to the seeded data. */
  seed?: (client: QueryClient) => void
}

/** The account screen with every query seeded, for stories and tests. */
export function AccountHarness({ role = 'trader', account, seed }: AccountHarnessProps) {
  return (
    <Providers
      path="/account"
      seed={(client) => {
        client.setQueryData(queryKeys.me, role === 'admin' ? admin : trader)
        seedAccount(client, account?.())
        seed?.(client)
      }}
      screens={[
        { path: 'account', element: <AccountScreen /> },
        { path: 'settings/:section?', element: <p>Settings screen</p> },
      ]}
    >
      <div className="h-dvh bg-background text-foreground">
        <Outlet />
      </div>
    </Providers>
  )
}
