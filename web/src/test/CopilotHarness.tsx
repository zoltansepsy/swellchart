import type { QueryClient } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'

import type { LayoutMode } from '@/app/layout'
import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { seedCopilot } from '@/test/copilotFixtures'
import { Providers } from '@/test/Providers'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

/** The open drawer over a seeded cache, its lazy panel loaded. Test code only. */
export async function renderCopilot({
  mode = 'desktop',
  seed,
  chat,
}: {
  mode?: LayoutMode
  seed?: Parameters<typeof seedCopilot>[1] | ((client: QueryClient) => void)
  /** The conversation to open; a new chat otherwise. */
  chat?: string
} = {}) {
  useUi.getState().setLayoutMode(mode)
  useCopilot.getState().claim('user-1')
  if (chat) useCopilot.getState().open(chat)
  useUi.getState().setCopilotOpen(true)
  let client!: QueryClient
  const view = render(
    <Providers
      seed={(c) => {
        client = c
        if (typeof seed === 'function') seed(c)
        else seedCopilot(c, seed)
      }}
    >
      <CopilotDrawer mode={mode} />
    </Providers>,
  )
  // Past the lazy load: the composer or the list is there.
  await screen.findByText(/Analysis, not advice|^Conversations$/, undefined, { timeout: 5_000 })
  return { ...view, client }
}
