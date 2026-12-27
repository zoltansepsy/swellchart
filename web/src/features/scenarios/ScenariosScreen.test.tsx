import { QueryClient } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { scenarioKeys, scenarioListPath } from '@/features/scenarios/api'
import { ScenariosScreen } from '@/features/scenarios/ScenariosScreen'
import { ApiError } from '@/lib/api'
import { countFigure } from '@/test/calibrationFixtures'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureScenarios, seedScenarioQueries } from '@/test/scenarioFixtures'
import { seedError, seedPending } from '@/test/seed'
import { useUi } from '@/stores/ui'

const INSTRUMENT = 'BTCUSDT@binance-spot'
const bars = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars, tf: '1d' })

function view(seed?: (client: QueryClient) => void, props = {}) {
  return render(
    <Providers path="/scenarios" seed={seed}>
      <ScenariosScreen {...props} />
    </Providers>,
  )
}
const seeded = (client: QueryClient) =>
  seedScenarioQueries(client, { instrument: INSTRUMENT, tf: '1d', scenarios })

beforeEach(() => {
  resetStores()
  useUi.setState({ instrument: INSTRUMENT, timeframe: '1d' })
  fakeApi({}) // the last close request fails: distances stay hidden
})
afterEach(() => vi.unstubAllGlobals())

describe('ScenariosScreen without instruments', () => {
  const withInstruments = (instruments: 'error' | never[]) =>
    render(
      <Providers path="/scenarios" instruments={instruments}>
        <ScenariosScreen />
      </Providers>,
    )
  it('says nothing is watched when the watchlist is empty', async () => {
    withInstruments([])
    expect(await screen.findByText('No instruments are watched')).toBeInTheDocument()
  })
  it('shows an error with Retry when the instruments fail to load', async () => {
    withInstruments('error')
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})

describe('ScenariosScreen', () => {
  it('shows the top five, then a disclosure for the candidates', async () => {
    view(seeded, { initialShowCandidates: false })
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Wave counts' }),
    ).toBeInTheDocument()
    const section = screen.getByRole('region', { name: 'Shown on the chart' })
    expect(within(section).getAllByRole('listitem')).toHaveLength(5)
    expect(screen.getByText(/a ranking, not a probability/)).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'More counts' })).toBeNull()
    const toggle = screen.getByRole('button', { name: 'Show 3 more counts' })
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(toggle)
    const candidates = screen.getByRole('region', { name: 'More counts' })
    expect(within(candidates).getAllByRole('listitem')).toHaveLength(3)
    expect(screen.getByRole('button', { name: 'Hide the other counts' })).toHaveAttribute(
      'aria-expanded',
      'true',
    )
  })

  it('shows a measured figure only when the API sends one', async () => {
    const plain = view(seeded)
    expect(plain.container.textContent).not.toContain('Measured on')
    plain.unmount()
    view((client) =>
      seedScenarioQueries(client, {
        instrument: INSTRUMENT,
        tf: '1d',
        scenarios: scenarios.map((s) => ({ ...s, calibrated: countFigure() })),
      }),
    )
    const section = await screen.findByRole('region', { name: 'Shown on the chart' })
    expect(section).toHaveTextContent('Measured on past counts: 43% reached target 1 (214 cases)')
  })

  it('opens a count in the inspector from its title', async () => {
    view(seeded)
    const section = await screen.findByRole('region', { name: 'Shown on the chart' })
    await userEvent.click(
      within(section).getAllByRole('button', { name: /^(Main count|Count \d)/ })[1]!,
    )
    expect(useUi.getState().selection).toEqual({
      kind: 'scenario',
      id: scenarios[1]!.scenario_id,
    })
    expect(within(section).getAllByRole('listitem')[1]).toHaveAttribute('aria-current', 'true')
  })

  it('[ and ] walk the visible counts', async () => {
    view(seeded, { initialShowCandidates: false })
    await screen.findByRole('region', { name: 'Shown on the chart' })
    expect(useUi.getState().scenarioOrder).toEqual(scenarios.slice(0, 5).map((s) => s.scenario_id))
    act(() => useUi.getState().cycleScenario(1))
    expect(useUi.getState().selection?.id).toBe(scenarios[0]!.scenario_id)
    act(() => useUi.getState().cycleScenario(1))
    expect(useUi.getState().selection?.id).toBe(scenarios[1]!.scenario_id)
  })

  it('walks the candidates too once they are open', async () => {
    view(seeded, { initialShowCandidates: true })
    await screen.findByRole('region', { name: 'More counts' })
    expect(useUi.getState().scenarioOrder).toHaveLength(8)
  })

  it('shows loading, empty, error and not-yet states', async () => {
    const key = scenarioKeys.current(INSTRUMENT, '1d')
    const pending = view((c) => seedPending(c, key))
    expect(await screen.findByRole('status', { name: /loading wave counts/i })).toBeInTheDocument()
    pending.unmount()

    const empty = view((c) =>
      seedScenarioQueries(c, { instrument: INSTRUMENT, tf: '1d', scenarios: [] }),
    )
    expect(
      await screen.findByRole('heading', { name: 'No wave counts on 1d yet' }),
    ).toBeInTheDocument()
    expect(
      screen.getByText('Counts appear after the next analysis run on this timeframe.'),
    ).toBeInTheDocument()
    empty.unmount()

    const failed = view((c) => seedError(c, key, new TypeError('down')))
    expect(await screen.findByRole('alert')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
    failed.unmount()

    view((c) => seedError(c, key, new ApiError(501, 'later')))
    expect(
      await screen.findByRole('heading', { name: 'Wave counts are not available yet' }),
    ).toBeInTheDocument()
  })

  it('the timeframe picker switches the query', async () => {
    const calls = fakeApi({
      [`GET ${scenarioListPath(INSTRUMENT, '4h')}`]: [
        200,
        { instrument: INSTRUMENT, scenarios: [] },
      ],
    })
    view(seeded)
    await screen.findByRole('region', { name: 'Shown on the chart' })
    await userEvent.click(screen.getByRole('radio', { name: '4h' }))
    expect(
      await screen.findByRole('heading', { name: 'No wave counts on 4h yet' }),
    ).toBeInTheDocument()
    expect(calls.some((c) => c.path === scenarioListPath(INSTRUMENT, '4h'))).toBe(true)
  })
})
