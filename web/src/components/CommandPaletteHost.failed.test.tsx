import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useShortcuts } from '@/app/useShortcuts'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { reloadPage } from '@/lib/reload'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

vi.mock('@/lib/reload', () => ({ reloadPage: vi.fn() }))
vi.mock('@/components/CommandPalette', () => {
  throw new TypeError('Failed to fetch dynamically imported module')
})

beforeEach(resetStores)

function Shortcuts() {
  useShortcuts()
  return null
}

describe('the palette when its code does not load', () => {
  it('offers a reload in the dialog, which still closes', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    useUi.setState({ paletteOpen: true })
    render(
      <Providers>
        <Shortcuts />
        <CommandPaletteHost />
      </Providers>,
    )
    expect(await screen.findByText('The command palette did not load')).toBeInTheDocument()
    const { timeframe, showGaps } = useUi.getState()
    await userEvent.keyboard('g1')
    expect(useUi.getState()).toMatchObject({ timeframe, showGaps })
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(reloadPage).toHaveBeenCalled()
    await userEvent.keyboard('{Escape}')
    expect(useUi.getState().paletteOpen).toBe(false)

    await userEvent.keyboard('{Control>}k{/Control}')
    expect(useUi.getState().paletteOpen).toBe(true)
    await userEvent.keyboard('{Control>}k{/Control}')
    expect(useUi.getState().paletteOpen).toBe(false)
  })
})
