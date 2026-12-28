import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useFolds } from '@/components/foldStore'
import { useReplay } from '@/features/mtf/replay/replayStore'
import { scenarioDetailPath, scenarioKeys } from '@/features/scenarios/api'
import { ScenarioDetails } from '@/features/scenarios/ScenarioDetails'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import {
  fixtureCorrection,
  fixtureDetail,
  seedLastClose,
  seedScenarioQueries,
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
  useFolds.setState({}, true)
  fakeApi({}) // every other request fails: the last close stays unknown
})
afterEach(() => vi.unstubAllGlobals())

describe('ScenarioDetails', () => {
  it('says nothing of today while a replay of its market runs', async () => {
    useReplay.getState().start(s.instrument, 1_700_000_000)
    view((c) => {
      seedScenarioQueries(c, { instrument: s.instrument, tf: '1d', scenarios })
      seedLastClose(c, {
        instrument: s.instrument,
        tf: '1d',
        bars: fixtureBars({ count: 300, tf: '1d' }),
      })
      c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s))
    })
    expect(await screen.findByText(/^Replay: what happened/)).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(
      /away|last close|reached|of the ranking|changed|Show on chart/i,
    )
    expect(screen.getByText('What would prove it wrong')).toBeInTheDocument()
    useReplay.getState().exit()
  })

  it('shows the sentence, the levels, the ranking and every fold from a seeded detail', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s)))
    expect(
      await screen.findByRole('heading', { name: /^Count 3: impulse (up|down)$/ }),
    ).toBeInTheDocument()
    expect(screen.getByText(/Intermediate degree · 1d ·/)).toBeInTheDocument()
    expect(screen.getByText('wave 5 of 5')).toBeInTheDocument()
    expect(screen.getByText(/Invalid (below|above)/)).toBeInTheDocument()
    expect(screen.getAllByText('Target 1').length).toBeGreaterThan(0)
    expect(screen.getByRole('meter', { name: 'Share of the ranking' })).toBeInTheDocument()
    expect(screen.getByText(/A ranking, not a probability/)).toBeInTheDocument()
    expect(screen.getByText('What would prove it wrong')).toBeInTheDocument()
    // The rule and the target bases, in the degree's notation.
    expect(
      screen.getAllByText(/wave \(5\) may not go (below|above) the end of wave \(4\)/i).length,
    ).toBeGreaterThan(0)
    expect(screen.getByText(/Wave \(5\) as 0\.618 times wave \(1\)/)).toBeInTheDocument()
    // Targets and score open as in Pro; the other two folds are closed.
    const table = screen.getByRole('table', { name: 'Why this score' })
    expect(within(table).getByText('Wave 2 pulled back a usual amount')).toBeInTheDocument()
    expect(within(table).getByText('Taken off: smaller waves not checked')).toBeInTheDocument()
    expect(screen.getByText(`Score`, { exact: false, selector: 'p' })).toBeInTheDocument()
    expect(screen.queryByText(/Target reached/)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /^How this count changed/ }))
    expect(screen.getByText(/Target reached/)).toBeInTheDocument()
  })

  it('lists every wave with its end, for the ones whose label the chart left out', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s)))
    await userEvent.click(await screen.findByRole('button', { name: /^Each wave/ }))
    const rows = within(screen.getByRole('list', { name: 'Waves' })).getAllByRole('listitem')
    expect(rows).toHaveLength(s.waves.length)
    expect(rows[0]).toHaveTextContent(/ ended at [\d,.]+, /)
    expect(rows.at(-1)).toHaveTextContent('in progress')
  })

  it('says a finished pattern is being corrected, and measures its targets', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureCorrection(s)))
    expect(
      (await screen.findAllByText(/impulse complete, correction in progress/i)).length,
    ).toBeGreaterThan(0)
    expect(screen.getByText(/The correction after it is still running/)).toBeInTheDocument()
    expect(
      screen.getByText(
        /The correction as 0\.382 times waves \(1\) to \(5\); The correction to the end of wave \(4\)/,
      ),
    ).toBeInTheDocument()
  })

  it('tells the end of an invalidated count at the top, in the past', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureTerminal(s, 'invalidated')))
    expect(await screen.findByText(/^What proved it wrong$/)).toBeInTheDocument()
    expect(screen.getByText('Not ranked any more')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('<1%')
    expect(document.body).not.toHaveTextContent(/of the ranking|would prove|in progress/)
    const top = screen.getAllByText(/Invalidated at /)[0]!
    expect(
      top.compareDocumentPosition(screen.getByRole('heading', { level: 3 })) &
        Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
  })

  it('does not call a wave of an ended count "in progress"', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureTerminal(s, 'invalidated')))
    await userEvent.click(await screen.findByRole('button', { name: /^Each wave/ }))
    const waves = screen.getByRole('list', { name: 'Waves' })
    expect(waves).toHaveTextContent('not finished when the count ended')
    expect(waves).not.toHaveTextContent('in progress')
  })

  it('says nothing about proof for a superseded count', async () => {
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureTerminal(s, 'superseded')))
    expect(await screen.findByText('Not ranked any more')).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/prove[ds]? it wrong/)
    expect(screen.getAllByText(/Replaced at /)[0]).toBeInTheDocument()
  })

  it('gives the share and the place once the list is loaded', async () => {
    view((c) => {
      seedScenarioQueries(c, { instrument: 'BTCUSDT@binance-spot', tf: '1d', scenarios })
      c.setQueryData(scenarioKeys.detail(id), fixtureDetail(s))
    })
    expect(
      await screen.findByText(
        (_, el) =>
          el?.tagName === 'SPAN' &&
          new RegExp(`^\\S+% of the ranking, third of ${scenarios.length} counts$`).test(
            el.textContent ?? '',
          ),
      ),
    ).toBeInTheDocument()
  })

  it('says what proves it wrong exactly, and the rule as people speak', async () => {
    const two = {
      ...s,
      direction: 'up' as const,
      invalidation: {
        price: 100,
        rule: 'wave 2 below the start of wave 1',
        trigger: 'trade_through' as const,
      },
    }
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(two)))
    expect(
      await screen.findByText(/^Any trade at or \w+ [\d,.]+ outside a spike candle\./),
    ).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent(/The rule:|\(trade through\)\./)
    expect(document.body).toHaveTextContent(/may not reach the start of wave/i)
  })

  it('warns under the level when the last close is past it', async () => {
    const past = {
      ...s,
      direction: 'up' as const,
      invalidation: {
        ...s.invalidation,
        price: 10_000_000,
        rule: 'wave 3 below the end of wave 2',
      },
      waves: s.waves.slice(0, 3).map((w, i) => ({ ...w, confirmed: i < 2 })),
    }
    view((c) => {
      seedLastClose(c, {
        instrument: s.instrument,
        tf: s.timeframe,
        bars: fixtureBars({ count: 300, tf: '1d' }),
      })
      c.setQueryData(scenarioKeys.detail(id), fixtureDetail(past))
    })
    expect(
      await screen.findByText(
        'The last close is below this level. The app checks the count again at its next analysis.',
      ),
    ).toBeInTheDocument()
  })

  it('says there is no level when the invalidation is at or below zero', async () => {
    const low = { ...s, invalidation: { ...s.invalidation, price: -26_820.57 } }
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureDetail(low)))
    expect(await screen.findByText('no level above zero')).toBeInTheDocument()
    expect(screen.getByText(/No price above zero/)).toBeInTheDocument()
    expect(document.body).not.toHaveTextContent('26,820')
  })

  it('shows the current count while the history loads', async () => {
    useFolds.setState({ 'count-changes': true })
    fakeApi({ [`GET ${scenarioDetailPath(id)}`]: () => new Promise(() => {}) })
    view((c) =>
      c.setQueryData(scenarioKeys.current('BTCUSDT@binance-spot', '1d'), {
        instrument: 'x',
        scenarios,
      }),
    )
    expect(
      await screen.findByRole('heading', { name: /^Count 3: impulse (up|down)$/ }),
    ).toBeInTheDocument()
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
    useFolds.setState({ 'count-changes': true })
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
    useFolds.setState({ 'count-changes': true })
    view((c) => c.setQueryData(scenarioKeys.detail(id), fixtureTerminal(s, 'invalidated')))
    expect(await screen.findByText('Invalidated', { selector: 'span' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Show on chart' })).toBeNull()
    expect(screen.getByText(/^Invalidated at/)).toBeInTheDocument()
  })
})
