import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { scenarioDetailPath, scenarioKeys } from '@/features/scenarios/api'
import { ScenarioDetails } from '@/features/scenarios/ScenarioDetails'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import {
  fixtureCorrection,
  fixtureTimeWindow,
  fixtureDetail,
  fixtureScenarios,
  fixtureTerminal,
} from '@/test/scenarioFixtures'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })
const s = scenarios[2]! // rank 3: has a target_hit event
const id = s.scenario_id

function view(seed?: (client: QueryClient) => void) {
  return render(
    <Providers path="/scenarios" seed={seed}>
      <ScenarioDetails id={id} />
    </Providers>,
  )
}

beforeEach(() => {
  resetStores()
  fakeApi({}) // every other request fails: the last close stays unknown
})
afterEach(() => vi.unstubAllGlobals())

describe('ScenarioDetails', () => {
  it('shows every section from a seeded detail', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s)))
    expect(await screen.findByRole('heading', { name: /^Impulse (up|down)$/ })).toBeInTheDocument()
    expect(screen.getByText(/Intermediate degree · 1d · as of/)).toBeInTheDocument()
    for (const name of [
      'Position',
      'Likelihood',
      'Invalidation',
      'Targets',
      'How this count evolved',
    ])
      expect(screen.getByRole('heading', { name })).toBeInTheDocument()
    expect(
      screen.getByRole('meter', { name: 'Relative likelihood among current counts' }),
    ).toBeInTheDocument()
    // The rule and the target bases, in the degree's notation.
    expect(
      screen.getAllByText(/wave \(5\) (below|above) the end of wave \(4\)/i).length,
    ).toBeGreaterThan(0)
    expect(screen.getAllByText(/\(5\) = 0\.618 × \(1\)/).length).toBeGreaterThan(0)
    const table = screen.getByRole('table')
    expect(within(table).getByText('Score breakdown')).toBeInTheDocument()
    expect(within(table).getByText('Wave 2 retracement')).toBeInTheDocument()
    expect(within(table).getByText('Penalties')).toBeInTheDocument()
    const history = screen.getByRole('list')
    expect(within(history).getAllByRole('listitem').length).toBeGreaterThan(2)
    expect(within(history).getByText(/Target reached/)).toBeInTheDocument()
  })

  it('says a finished pattern is being corrected, and measures its targets', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureCorrection(s)))
    expect(
      (await screen.findAllByText(/impulse complete, correction in progress/i)).length,
    ).toBeGreaterThan(0)
    expect(
      screen.getAllByText(/Correction = 0\.382 × \(1\)–\(5\), Correction at the end of \(4\)/)
        .length,
    ).toBeGreaterThan(0)
  })

  it('gives each target its time window, or says why there is none', async () => {
    const windowed = fixtureTimeWindow(s, {
      start: '2099-03-12T00:00:00Z',
      likely: '2099-05-08T00:00:00Z',
      end: '2099-08-04T00:00:00Z',
      basis: '1',
    })
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(windowed)))
    expect(
      (await screen.findAllByText(/most likely around .* \(0\.618–1\.618 × wave \(1\)\)/)).length,
    ).toBe(windowed.targets.length)
    expect(screen.getByText(/not a promise/)).toBeInTheDocument()
  })

  it('says why a target has no time window when windows are on', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(fixtureTimeWindow(s, null))))
    expect(
      (await screen.findAllByText('No time window: no finished wave to compare with.')).length,
    ).toBe(s.targets.length)
    expect(screen.queryByText(/not a promise/)).not.toBeInTheDocument()
  })

  it('says nothing about time windows when they are off', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s)))
    await screen.findByRole('heading', { name: 'Targets' })
    expect(screen.queryByText(/time window/i)).not.toBeInTheDocument()
  })

  it('says there is no level when the invalidation is at or below zero', async () => {
    const low = { ...s, invalidation: { ...s.invalidation, price: -26_820.57 } }
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(low)))
    const section = (await screen.findByRole('heading', { name: 'Invalidation' })).parentElement!
    expect(within(section).getByText('no level above zero')).toBeInTheDocument()
    expect(section).not.toHaveTextContent('26,820')
    expect(section).not.toHaveTextContent('from the last close')
  })

  it('shows the current count while the history loads', async () => {
    fakeApi({ [`GET ${scenarioDetailPath(id)}`]: () => new Promise(() => {}) })
    view((c) =>
      c.setQueryData(scenarioKeys.current('BTCUSDT@binance-spot', '1d'), {
        instrument: 'x',
        scenarios,
      }),
    )
    expect(await screen.findByRole('heading', { name: /^Impulse (up|down)$/ })).toBeInTheDocument()
    expect(screen.getByRole('status', { name: /loading history/i })).toBeInTheDocument()
  })

  it('says a count was not found on a 404, and clears the selection', async () => {
    fakeApi({ [`GET ${scenarioDetailPath(id)}`]: [404, { detail: 'Unknown scenario' }] })
    useUi.getState().select({ kind: 'scenario', id })
    view()
    expect(
      await screen.findByRole('heading', { name: 'This count was not found' }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
    expect(useUi.getState().selection).toBeNull()
  })

  it('shows an error with a retry', async () => {
    const calls = fakeApi({ [`GET ${scenarioDetailPath(id)}`]: [500, { detail: 'boom' }] })
    view()
    await screen.findByRole('alert')
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(calls.filter((c) => c.path === scenarioDetailPath(id)).length).toBeGreaterThan(1)
  })

  it('"Show on chart" sets the instrument, timeframe, route and selection', async () => {
    useUi.setState({ instrument: 'ES@cme-continuous', timeframe: '4h' })
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s)))
    await userEvent.click(await screen.findByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState()).toMatchObject({
      instrument: 'BTCUSDT@binance-spot',
      timeframe: '1d',
      selection: { kind: 'scenario', id },
    })
  })

  it('"Explain" opens the copilot on the count', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s)))
    await userEvent.click(await screen.findByRole('button', { name: 'Explain' }))
    expect(useUi.getState().copilotOpen).toBe(true)
    const chat = useCopilot.getState()
    expect(chat.drafts[chat.active]!.topic).toMatchObject({
      kind: 'scenario',
      id,
      title: expect.stringMatching(/\(1d\)$/),
    })
  })

  it('says so when the count is not in the current list, and offers no rank or chart jump', async () => {
    view((c) => {
      c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s))
      c.setQueryData(scenarioKeys.current(s.instrument, '1d'), {
        instrument: s.instrument,
        scenarios: scenarios.filter((x) => x.scenario_id !== id),
      })
    })
    expect(await screen.findByText(/Not among the current counts/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show on chart' })).toBeNull()
    expect(screen.queryByText('3', { selector: 'span' })).toBeNull()
  })

  it('trusts current: false from the server even when the list still has the id', async () => {
    view((c) => {
      c.setQueryData(scenarioKeys.detail(id), fixtureDetail({ ...s, current: false }))
      c.setQueryData(scenarioKeys.current(s.instrument, '1d'), {
        instrument: s.instrument,
        scenarios,
      })
    })
    expect(await screen.findByText(/Not among the current counts/)).toBeInTheDocument()
  })

  it('says a completed count that left the top 20 left it, not that it ended', async () => {
    view((c) =>
      c.setQueryData(
        scenarioKeys.detail(id),
        fixtureDetail({
          ...s,
          status: 'completed',
          rank: null,
          current: false,
          left_as_of: '2030-01-01T00:00:00Z',
        }),
      ),
    )
    expect(await screen.findByText(/Not among the current counts/)).toBeInTheDocument()
    expect(screen.getByText(/left the top 20/)).toBeInTheDocument()
    expect(screen.queryByText(/has ended/)).toBeNull()
  })

  it('links a replaced count to the one that replaced it', async () => {
    const base = fixtureTerminal(s, 'superseded')
    const detail = {
      ...base,
      events: base.events.map((e) =>
        e.type === 'superseded' ? { ...e, payload: { ...e.payload, by: 'scn-successor' } } : e,
      ),
    }
    view((c) => c.setQueryData(scenarioKeys.detail(id), detail))
    await userEvent.click(await screen.findByRole('button', { name: 'Replaced by another count' }))
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-successor' })
  })

  it('has no "Show on chart" for a count that left the stored set', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureTerminal(s, 'invalidated')))
    expect(await screen.findByText('Invalidated', { selector: 'span' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show on chart' })).toBeNull()
    expect(screen.getByText(/^Invalidated at/)).toBeInTheDocument()
  })
})
