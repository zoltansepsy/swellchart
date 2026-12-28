import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { useBlocker, useLocation, useNavigate } from 'react-router'
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { useShortcuts } from '@/app/useShortcuts'
import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { HelpHost } from '@/components/HelpHost'
import { Hint } from '@/components/Hint'
import { showHelp, useHelp } from '@/features/help/helpStore'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { Providers } from '@/test/Providers'

// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(async () => {
  await import('@/features/help/HelpPanel')
  await import('@/features/help/termTexts')
  await import('@/components/CommandPalette')
})

beforeEach(() => {
  resetStores()
  useHelp.setState(useHelp.getInitialState(), true)
})
afterEach(() => vi.restoreAllMocks())

let go: ReturnType<typeof useNavigate>

function Where({ block }: { block?: boolean }) {
  useShortcuts()
  const navigate = useNavigate()
  useEffect(() => {
    go = navigate
  })
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) =>
      block === true && currentLocation.pathname !== nextLocation.pathname,
  )
  const { pathname, search } = useLocation()
  return (
    <main id="main" tabIndex={-1}>
      <p data-testid="where">{pathname + search}</p>
      <p data-testid="blocked">{blocker.state}</p>
      <Hint term="stop">Stop</Hint>
    </main>
  )
}

function app(path = '/plans?x=1', block = false) {
  return render(
    <Providers path={path}>
      <Where block={block} />
      <HelpHost />
      <CommandPaletteHost />
    </Providers>,
  )
}

const panel = () => screen.findByRole('dialog', { name: 'Help' })
const gone = () => waitFor(() => expect(screen.queryByRole('dialog', { name: 'Help' })).toBeNull())
const where = () => screen.getByTestId('where').textContent

describe('the help panel', () => {
  it('opens with ?, lists the words of the screen and gives the focus back on Esc', async () => {
    app()
    const opener = screen.getByRole('button', { name: 'What is Stop?' })
    opener.focus()
    await userEvent.keyboard('?')
    const help = await panel()
    expect(await within(help).findByText('On this screen: Plans')).toBeInTheDocument()
    // Keys do nothing to the chart behind it.
    await userEvent.click(within(help).getByText('What the app does'))
    await userEvent.keyboard('2')
    expect(useUi.getState().timeframe).toBe('1d')
    await userEvent.keyboard('{Escape}')
    await gone()
    expect(opener).toHaveFocus()
  })

  it('is two presses from a word: its hint, then More in Help', async () => {
    app()
    const hint = screen.getByRole('button', { name: 'What is Stop?' })
    await userEvent.click(hint)
    await userEvent.click(await screen.findByRole('button', { name: 'More in Help →' }))
    const help = await panel()
    const heading = await within(help).findByRole('heading', { name: 'Stop', level: 3 })
    expect(heading).toHaveFocus()
    expect(within(help).getByText(/The price at which the loss is taken/)).toBeInTheDocument()
    await userEvent.click(within(help).getByRole('button', { name: 'Close' }))
    await gone()
    expect(hint).toHaveFocus()
  })

  it('finds a word by its old name and goes back to the list', async () => {
    app()
    act(() => showHelp())
    const help = await panel()
    const search = await within(help).findByRole('searchbox')
    expect(search).toHaveFocus()
    await userEvent.type(search, 'FVG')
    await userEvent.click(within(help).getByRole('button', { name: /^Fair value gap/ }))
    expect(within(help).getByRole('heading', { name: 'Fair value gap' })).toBeInTheDocument()
    await userEvent.click(within(help).getByRole('button', { name: 'All words' }))
    expect(within(help).getByText('On this screen: Plans')).toBeInTheDocument()
    await userEvent.type(within(help).getByRole('searchbox'), 'qqqq')
    expect(within(help).getByText(/No word found/)).toBeInTheDocument()
  })

  it('has every term in one of its groups', async () => {
    app()
    act(() => showHelp())
    const help = await panel()
    await within(help).findByText('All words')
    let words = 0
    for (const button of within(help).getAllByRole('button', { expanded: false })) {
      const count = /(\d+) words$/.exec(button.textContent ?? '')
      if (count && !button.textContent!.startsWith('More words')) words += Number(count[1])
    }
    const { KEYS } = await import('@/features/help/search')
    expect(words).toBe(KEYS.length)
  })

  it('only fills the copilot’s field in, and sends nothing', async () => {
    const fetching = vi.spyOn(globalThis, 'fetch')
    app()
    act(() => showHelp('liquidation'))
    const help = await panel()
    await userEvent.click(
      await within(help).findByRole('button', { name: 'Ask the copilot about this' }),
    )
    await gone()
    const { drafts, active, turns } = useCopilot.getState()
    expect(drafts[active]?.text).toContain('“Liquidation”')
    expect(turns).toEqual({})
    expect(fetching).not.toHaveBeenCalled()
    expect(useUi.getState().copilotOpen).toBe(true)
    await waitFor(() => expect(useCopilot.getState().wantFocus).toBe(true))
  })

  it('shows a word on its screen', async () => {
    app('/plans')
    act(() => showHelp('received'))
    const help = await panel()
    expect(await within(help).findByText(/Opens News\./)).toBeInTheDocument()
    await userEvent.click(within(help).getByRole('button', { name: 'Show me' }))
    await gone()
    expect(where()).toBe('/news')
  })

  it('leaves unsaved changes alone', async () => {
    app('/settings', true)
    act(() => showHelp('received'))
    const help = await panel()
    await userEvent.click(await within(help).findByRole('button', { name: 'Show me' }))
    await gone()
    expect(where()).toBe('/settings')
    expect(screen.getByTestId('blocked')).toHaveTextContent('blocked')
  })

  it('is closed by the back button on a phone, and the screen stays', async () => {
    setViewport({ width: 390, height: 844, coarse: true })
    app('/chart')
    await act(() => go('/plans?x=1'))
    act(() => showHelp())
    await panel()
    await act(() => go(-1))
    await gone()
    expect(where()).toBe('/plans?x=1')
  })

  it('takes its history entry away when closed on a phone', async () => {
    setViewport({ width: 390, height: 844, coarse: true })
    app('/chart')
    await act(() => go('/plans'))
    act(() => showHelp())
    await panel()
    await userEvent.keyboard('{Escape}')
    await gone()
    expect(where()).toBe('/plans')
    await act(() => go(-1))
    expect(where()).toBe('/chart')
  })

  it('puts the screen of Show me in place of its own entry', async () => {
    setViewport({ width: 390, height: 844, coarse: true })
    app('/chart')
    await act(() => go('/plans'))
    act(() => showHelp('received'))
    const help = await panel()
    await userEvent.click(await within(help).findByRole('button', { name: 'Show me' }))
    await waitFor(() => expect(where()).toBe('/news'))
    await act(() => go(-1))
    expect(where()).toBe('/plans')
  })

  it('opens at a word chosen in the palette', async () => {
    app()
    act(() => useUi.setState({ paletteOpen: true }))
    await userEvent.type(await screen.findByRole('combobox'), 'Liquidation')
    await userEvent.click(await screen.findByRole('option', { name: 'Help: Liquidation' }))
    const help = await panel()
    expect(
      await within(help).findByRole('heading', { name: 'Liquidation', level: 3 }),
    ).toBeInTheDocument()
  })
})
