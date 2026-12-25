import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useState } from 'react'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { BottomDrawer } from '@/app/shell/BottomDrawer'
import { Inspector } from '@/app/shell/Inspector'
import { ShellHeader } from '@/app/shell/ShellHeader'
import { SidePanel } from '@/app/shell/SidePanel'
import { DetailSheet } from '@/app/shell/PhoneSheets'
import { BottomSheet } from '@/components/BottomSheet'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { events, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useLive } from '@/stores/live'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)
// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(() => import('@/features/copilot/panel/CopilotPanel'))
beforeAll(() => import('@/components/CommandPalette'))

/** Focus must come back to what opened a surface, not fall to <body> (spec: keyboard navigation). */
describe('focus returns on close', () => {
  it('BottomSheet: to the button that opened it', async () => {
    function Host() {
      const [open, setOpen] = useState(false)
      return (
        <>
          <button onClick={() => setOpen(true)}>Open sheet</button>
          <BottomSheet open={open} onOpenChange={setOpen} title="Sheet">
            <p>Body</p>
          </BottomSheet>
        </>
      )
    }
    render(<Host />)
    const opener = screen.getByRole('button', { name: 'Open sheet' })
    await userEvent.click(opener)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(opener).toHaveFocus()
  })

  it('BottomSheet: has a Close button', async () => {
    const closed: boolean[] = []
    render(
      <BottomSheet open onOpenChange={(o) => closed.push(o)} title="Sheet">
        <p>Body</p>
      </BottomSheet>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Close' }))
    expect(closed).toEqual([false])
  })

  it('command palette: to the button that opened it', async () => {
    render(
      <Providers>
        <button onClick={() => useUi.getState().setPaletteOpen(true)}>Search</button>
        <CommandPaletteHost />
      </Providers>,
    )
    const opener = await screen.findByRole('button', { name: 'Search' })
    await userEvent.click(opener)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(opener).toHaveFocus()
  })

  it('copilot sheet on phone: to the button that opened it', async () => {
    render(
      <Providers>
        <button onClick={() => useUi.getState().setCopilotOpen(true)}>Ask</button>
        <CopilotDrawer mode="phone" />
      </Providers>,
    )
    const opener = await screen.findByRole('button', { name: 'Ask' })
    await userEvent.click(opener)
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(opener).toHaveFocus()
  })

  it('copilot panel: Escape gives focus back to what opened it, else to its button', async () => {
    function Host() {
      const [shown, setShown] = useState(true)
      return (
        <>
          <ShellHeader mode="desktop" />
          {shown && <button onClick={() => useUi.getState().setCopilotOpen(true)}>Ask</button>}
          <button onClick={() => setShown(false)}>Remove opener</button>
          <CopilotDrawer mode="desktop" />
        </>
      )
    }
    render(
      <Providers>
        <Host />
      </Providers>,
    )
    const opener = await screen.findByRole('button', { name: 'Ask' })
    const field = () => screen.findByRole('textbox', { name: 'Question for the copilot' })

    await userEvent.click(opener)
    await vi.waitFor(async () => expect(await field()).toHaveFocus())
    await userEvent.keyboard('{Escape}')
    expect(opener).toHaveFocus()

    await userEvent.click(opener)
    await vi.waitFor(async () => expect(await field()).toHaveFocus())
    act(() => screen.getByRole('button', { name: 'Remove opener' }).click())
    await userEvent.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: 'Copilot' })).toHaveFocus()

    // Closed from outside: focus that is not in the panel stays where it is.
    act(() => useUi.getState().setCopilotOpen(true))
    const elsewhere = screen.getByRole('button', { name: 'Remove opener' })
    act(() => elsewhere.focus())
    act(() => useUi.getState().setCopilotOpen(false))
    expect(elsewhere).toHaveFocus()
  })

  it('inspector: to its header button', async () => {
    render(
      <Providers>
        <ShellHeader mode="desktop" />
        <Inspector />
      </Providers>,
    )
    const toggle = await screen.findByRole('button', { name: 'Inspector' })
    await userEvent.click(toggle)
    await userEvent.click(await screen.findByRole('button', { name: 'Close inspector' }))
    expect(toggle).toHaveFocus()
  })

  it('bottom drawer: to its header button', async () => {
    render(
      <Providers>
        <ShellHeader mode="desktop" />
        <BottomDrawer />
      </Providers>,
    )
    const toggle = await screen.findByRole('button', { name: 'Gaps, plans and news' })
    await userEvent.click(toggle)
    await userEvent.click(await screen.findByRole('button', { name: 'Close drawer' }))
    expect(toggle).toHaveFocus()
  })

  it('tablet side panel: to its header button, also after Escape', async () => {
    render(
      <Providers>
        <ShellHeader mode="tablet" />
        <SidePanel />
      </Providers>,
    )
    const toggle = await screen.findByRole('button', { name: 'Side panel' })
    await userEvent.click(toggle)
    await userEvent.click(await screen.findByRole('button', { name: 'Close side panel' }))
    expect(toggle).toHaveFocus()

    await userEvent.click(toggle)
    const panel = await screen.findByRole('complementary', { name: 'Side panel' })
    act(() => panel.querySelector<HTMLElement>('[role="tab"]')!.focus())
    await userEvent.keyboard('{Escape}')
    expect(toggle).toHaveFocus()
  })

  it('details sheet opened from a tray item: back to the bell', async () => {
    useUi.getState().setLayoutMode('phone')
    useLive.getState().receive(events[0]!)
    render(
      <Providers>
        <ShellHeader mode="phone" />
        <DetailSheet />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    await userEvent.click(await screen.findByRole('button', { name: /Wave count update/ }))
    expect(await screen.findByRole('dialog', { name: 'Scenario' })).toBeInTheDocument()
    await userEvent.keyboard('{Escape}')
    expect(screen.getByRole('button', { name: 'Notifications' })).toHaveFocus()
  })
})
