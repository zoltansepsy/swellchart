import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, expect, it, vi } from 'vitest'

import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { reloadPage } from '@/lib/reload'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

vi.mock('@/lib/reload', () => ({ reloadPage: vi.fn() }))
// As a chunk that did not load: the panel cannot be rendered.
vi.mock('@/features/copilot/panel/CopilotPanel', () => ({
  default: () => {
    throw new TypeError('Failed to fetch dynamically imported module')
  },
}))

beforeEach(resetStores)

it('keeps the drawer when the panel cannot be loaded, and offers to load the page again', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => {})
  useUi.getState().setCopilotOpen(true)
  render(
    <Providers>
      <CopilotDrawer mode="desktop" />
    </Providers>,
  )
  const retry = await screen.findByRole('button', { name: /try again|retry/i })
  expect(screen.getByRole('button', { name: 'Close copilot' })).toBeInTheDocument()
  await userEvent.click(retry)
  expect(reloadPage).toHaveBeenCalledOnce()
})
