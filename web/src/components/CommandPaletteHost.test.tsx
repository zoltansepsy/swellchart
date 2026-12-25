import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useShortcuts } from '@/app/useShortcuts'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

/** The palette's code arrives when a test says so. */
const chunk = vi.hoisted(() => {
  let arrive = () => {}
  const gate = new Promise<void>((resolve) => (arrive = resolve))
  return { gate, arrive: () => arrive() }
})

vi.mock('@/components/CommandPalette', async (original) => {
  const module = await original()
  await chunk.gate
  return module as object
})

beforeEach(resetStores)

function Shortcuts() {
  useShortcuts()
  return null
}

function renderHost() {
  render(
    <Providers>
      <button onClick={() => useUi.getState().setPaletteOpen(true)}>Search everything</button>
      <Shortcuts />
      <CommandPaletteHost />
    </Providers>,
  )
  return screen.findByRole('button', { name: 'Search everything' })
}

// In order: the code arrives in the third test and stays.
describe('the palette before its code is there', () => {
  it('closes with a second Ctrl K, and gives the focus back', async () => {
    const opener = await renderHost()
    act(() => opener.focus())
    await userEvent.keyboard('{Control>}k{/Control}')
    expect(screen.getByRole('textbox', { name: 'Search' })).toHaveFocus()
    await userEvent.keyboard('{Control>}k{/Control}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(opener).toHaveFocus()
  })

  it('closes with Escape after a click, and gives the focus back', async () => {
    const opener = await renderHost()
    await userEvent.click(opener)
    expect(screen.getByRole('textbox', { name: 'Search' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(opener).toHaveFocus()
  })

  it('keeps what is typed, away from the shortcuts, and hands it to the palette', async () => {
    const opener = await renderHost()
    act(() => opener.focus())
    const { timeframe, showGaps } = useUi.getState()
    await userEvent.keyboard('{Control>}k{/Control}')
    await userEvent.keyboard('g1')
    expect(useUi.getState()).toMatchObject({ timeframe, showGaps })

    await act(async () => chunk.arrive())
    const input = await screen.findByRole('combobox')
    expect(input).toHaveValue('g1')
    expect(input).toHaveFocus()
    await userEvent.keyboard('h')
    expect(input).toHaveValue('g1h')

    await userEvent.keyboard('{Escape}')
    expect(opener).toHaveFocus()
    await userEvent.click(opener)
    expect(await screen.findByRole('combobox')).toHaveValue('')
  })

  it('opens at once by key the next time, with the focus in its input', async () => {
    await renderHost()
    await userEvent.keyboard('{Control>}k{/Control}')
    expect(await screen.findByRole('combobox')).toHaveFocus()
  })
})
