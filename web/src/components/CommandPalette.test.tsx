import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { CommandPalette } from '@/components/CommandPalette'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios, seedScenarioQueries } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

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
      <CommandPalette />
    </Providers>,
  )
}

describe('command palette wave counts', () => {
  it('lists the top five counts and selects one', async () => {
    renderPalette()
    const group = (await screen.findByText('Wave counts')).closest('[cmdk-group]') as HTMLElement
    const items = within(group).getAllByRole('option')
    expect(items).toHaveLength(5)
    expect(items[0]).toHaveTextContent(/Impulse (up|down)/)
    expect(items[0]).toHaveTextContent('%')
    await userEvent.click(items[1]!)
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: scenarios[1]!.scenario_id })
    expect(useUi.getState().paletteOpen).toBe(false)
  })

  it('has no group when no counts are stored', async () => {
    renderPalette([])
    await screen.findByText('Overlays')
    expect(screen.queryByText('Wave counts')).not.toBeInTheDocument()
  })

  it('toggles the scenarios overlay', async () => {
    renderPalette()
    await userEvent.click(await screen.findByRole('option', { name: /Scenarios off/ }))
    expect(useUi.getState().showScenarios).toBe(false)
  })
})
