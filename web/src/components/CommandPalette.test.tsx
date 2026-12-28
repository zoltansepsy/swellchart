import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'

import { CommandPaletteHost } from '@/components/CommandPaletteHost'
import { CopilotDrawer } from '@/features/copilot/CopilotDrawer'
import { seedAccount } from '@/test/accountFixtures'
import { seedCopilot } from '@/test/copilotFixtures'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios, seedScenarioQueries } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

// Loaded here first: on a busy machine the first load takes more than a query's one second.
beforeAll(() => import('@/components/CommandPalette'))

const INSTRUMENT = 'BTCUSDT@binance-spot'
const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: INSTRUMENT, timeframe: '1d', paletteOpen: true })
})

function renderPalette(list = scenarios) {
  return render(
    <Providers
      seed={(client: QueryClient) => {
        seedScenarioQueries(client, { instrument: INSTRUMENT, tf: '1d', scenarios: list })
      }}
    >
      <CommandPaletteHost />
    </Providers>,
  )
}

describe('command palette wave counts', () => {
  it('lists the top five counts and selects one', async () => {
    renderPalette()
    const group = (
      await screen.findByText('Wave counts', { selector: '[cmdk-group-heading]' })
    ).closest('[cmdk-group]') as HTMLElement
    const items = within(group).getAllByRole('option')
    expect(items).toHaveLength(5)
    expect(items[0]).toHaveTextContent(/Impulse (up|down)/)
    expect(items[0]).toHaveTextContent(/% of the ranking$/)
    await userEvent.click(items[1]!)
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: scenarios[1]!.scenario_id })
    expect(useUi.getState().paletteOpen).toBe(false)
  })

  it('has no group when no counts are stored', async () => {
    renderPalette([])
    await screen.findByText('Layers')
    expect(
      screen.queryByText('Wave counts', { selector: '[cmdk-group-heading]' }),
    ).not.toBeInTheDocument()
  })

  it('toggles the wave counts overlay', async () => {
    renderPalette()
    await userEvent.click(await screen.findByRole('option', { name: /Wave counts off/ }))
    expect(useUi.getState().showScenarios).toBe(false)
  })

  it('offers the positions switch only with a connected account', async () => {
    const { unmount } = renderPalette()
    await screen.findByRole('option', { name: /CME gaps off/ })
    expect(screen.queryByRole('option', { name: /Your position/ })).toBeNull()
    unmount()
    render(
      <Providers seed={(client) => seedAccount(client)}>
        <CommandPaletteHost />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('option', { name: 'Your position off' }))
    expect(useUi.getState().showPositions).toBe(false)
  })
})

describe('asking the copilot from the palette', () => {
  const options = () => screen.getAllByRole('option')
  const ask = () => screen.getByRole('option', { name: /^Ask the copilot/ })
  const type = async (text: string) => userEvent.type(await screen.findByRole('combobox'), text)

  it('puts a question first and selected', async () => {
    renderPalette()
    await type('why is rank one first?')
    expect(options()[0]).toBe(ask())
    expect(ask()).toHaveAttribute('aria-selected', 'true')
    expect(ask()).toHaveTextContent('Ask the copilot: "why is rank one first?"')
  })

  it('stays last for a search, which keeps its own first match', async () => {
    renderPalette()
    await type('btc')
    expect(options().at(-1)).toBe(ask())
    expect(options()[0]).toHaveAttribute('aria-selected', 'true')
    expect(options()[0]).toHaveTextContent('BTC')
  })

  it('is the plain item for its own name', async () => {
    renderPalette()
    await type('copilot')
    expect(ask()).toHaveTextContent(/^Ask the copilot$/)
  })

  it('fills the composer, which gets the focus, and sends nothing', async () => {
    const calls = fakeApi({})
    useUi.setState({ paletteOpen: false })
    render(
      <Providers
        seed={(client) => {
          seedScenarioQueries(client, { instrument: INSTRUMENT, tf: '1d', scenarios })
          seedCopilot(client)
        }}
      >
        <button onClick={() => useUi.getState().setPaletteOpen(true)}>Search</button>
        <CommandPaletteHost />
        <CopilotDrawer mode="desktop" />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Search' }))
    await type('what is gap 4?')
    await userEvent.keyboard('{Enter}')
    const field = await screen.findByRole('textbox', { name: 'Question for the copilot' })
    await vi.waitFor(() => expect(field).toHaveFocus())
    expect(field).toHaveValue('what is gap 4?')
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(0)
    vi.unstubAllGlobals()
  })
})
