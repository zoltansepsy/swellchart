import type { QueryClient } from '@tanstack/react-query'
import { Outlet } from 'react-router'

import { SettingsScreen } from '@/features/settings/SettingsScreen'
import { Providers } from '@/test/Providers'
import { seedSettings } from '@/test/settingsFixtures'
import type { Me } from '@/features/auth/me'

interface SettingsHarnessProps {
  /** Where to start, e.g. '/settings/risk'. */
  path?: string
  role?: Me['role']
  /** Replaces or adds to the seeded data. */
  seed?: (client: QueryClient) => void
}

/** The Settings screen with every query seeded, for stories and tests. */
export function SettingsHarness({
  path = '/settings',
  role = 'trader',
  seed,
}: SettingsHarnessProps) {
  return (
    <Providers
      path={path}
      instruments={undefined}
      seed={(client) => {
        seedSettings(client, { role })
        seed?.(client)
      }}
      screens={[{ path: 'settings/:section?', element: <SettingsScreen /> }]}
    >
      <div className="min-h-dvh bg-background text-foreground">
        <Outlet />
      </div>
    </Providers>
  )
}
