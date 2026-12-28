import { act, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useReplay } from '@/features/mtf/replay/replayStore'
import { scenarioDetailPath } from '@/features/scenarios/api'
import { renderCopilot } from '@/test/CopilotHarness'
import { fixtureMessage, fixtureReply } from '@/test/copilotFixtures'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { fixtureGap } from '@/test/gapFixtures'
import { fixturePlan } from '@/test/planFixtures'
import { fixtureDetail, fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

beforeEach(() => {
  resetStores()
  useReplay.getState().exit()
  useUi.setState({ instrument: 'BTC@cme-continuous', timeframe: '4h' })
})
afterEach(() => vi.unstubAllGlobals())

const scenario = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })[0]!
const ID = scenario.scenario_id
const path = `GET ${scenarioDetailPath(ID)}`

const open = (content: string, mode: 'desktop' | 'phone' = 'desktop') =>
  renderCopilot({
    mode,
    chat: '17',
    seed: { messages: [fixtureMessage(), fixtureReply({ content })] },
  })
const chip = (name: RegExp | string) =>
  screen.getByRole('button', { name: new RegExp(`^${name}, show on the chart`) })

describe('pressing a citation', () => {
  it('shows a count on its chart, with the details under the chat', async () => {
    fakeApi({ [path]: [200, fixtureDetail(scenario)] })
    useReplay.setState({ instrument: 'x', time: 1, now: 2 })
    useUi.setState({ showScenarios: false })
    await open(`See [scenario ${ID}].`)
    const panel = screen.getByRole('complementary', { name: 'Copilot' })
    const button = screen.getByRole('button', { name: /, show on the chart$/ })
    await userEvent.click(button)
    await waitFor(() => expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: ID }))
    expect(useUi.getState()).toMatchObject({
      instrument: scenario.instrument,
      timeframe: '1d',
      showScenarios: true,
      copilotOpen: true,
      inspectorOpen: false,
      underCopilot: 'inspector',
    })
    expect(useReplay.getState().instrument).toBeNull()
    expect(screen.getByRole('complementary', { name: 'Copilot' })).toBe(panel)
    expect(button).toHaveFocus()
  })

  it('on phone closes the sheet so the chart shows', async () => {
    fakeApi({ [path]: [200, fixtureDetail(scenario)] })
    await open(`See [scenario ${ID}].`, 'phone')
    await userEvent.click(screen.getByRole('button', { name: /, show on the chart$/ }))
    await waitFor(() => expect(useUi.getState().copilotOpen).toBe(false))
    expect(useUi.getState()).toMatchObject({
      selection: { kind: 'scenario', id: ID },
      detailSheetOpen: false,
    })
  })

  it('says why an ended count is not drawn and offers its details', async () => {
    const detail = fixtureDetail(scenario)
    fakeApi({ [path]: [200, { ...detail, scenario: { ...detail.scenario, current: false } }] })
    await open(`See [scenario ${ID}].`)
    await userEvent.click(screen.getByRole('button', { name: /, show on the chart$/ }))
    expect(await screen.findByText(/no longer current/)).toBeInTheDocument()
    expect(useUi.getState().selection).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'Show details' }))
    expect(useUi.getState()).toMatchObject({ copilotOpen: false, inspectorOpen: true })
  })

  it('shows a gap, leaving the grid, which draws none', async () => {
    const gap = fixtureGap({ id: 4512 })
    fakeApi({ 'GET /gaps?id=4512&hidden=all&source=all': [200, { gaps: [gap], total: 1 }] })
    useUi.setState({ chartLayout: 'grid', showGaps: false })
    await open('See [gap 4512].')
    await userEvent.click(chip('Gap 4512'))
    await waitFor(() => expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '4512' }))
    expect(useUi.getState()).toMatchObject({
      chartLayout: 'single',
      showGaps: true,
      copilotOpen: true,
    })
  })

  it('says why an untracked gap is not drawn', async () => {
    const gap = fixtureGap({ id: 7, tracked: false })
    fakeApi({ 'GET /gaps?id=7&hidden=all&source=all': [200, { gaps: [gap], total: 1 }] })
    await open('See [gap 7].')
    await userEvent.click(chip('Gap 7'))
    expect(await screen.findByText(/Fill state is not tracked/)).toBeInTheDocument()
  })

  it('shows a plan on its chart', async () => {
    const plan = fixturePlan()
    fakeApi({ 'GET /plans/101': [200, plan] })
    await open('See [plan 101].')
    await userEvent.click(chip('Plan 101'))
    await waitFor(() => expect(useUi.getState().selection).toEqual({ kind: 'plan', id: '101' }))
    expect(useUi.getState()).toMatchObject({
      instrument: plan.instrument,
      timeframe: plan.timeframe,
      copilotOpen: true,
    })
  })

  it('says why a plan of an unwatched market is not drawn, and when there is no such plan', async () => {
    const plan = fixturePlan({ instrument: 'X@y-perp', analysis_instrument: 'X@y-spot' })
    fakeApi({
      'GET /plans/101': [200, plan],
      'GET /plans/9': [404, { detail: 'Unknown plan' }],
    })
    await open('See [plan 101] and [plan 9].')
    await userEvent.click(chip('Plan 101'))
    expect(await screen.findByText(/not on the watchlist/)).toBeInTheDocument()
    expect(useUi.getState().selection).toBeNull()
    await userEvent.click(chip('Plan 9'))
    expect(await screen.findByText(/This plan was not found/)).toBeInTheDocument()
  })

  it('says when an id does not exist, without asking for one that cannot', async () => {
    const calls = fakeApi({
      'GET /scenarios/x-1d-9?history_limit=100': [404, { detail: 'Unknown scenario' }],
    })
    await open('[scenario x-1d-9] and [plan 99999999999999999999]')
    await userEvent.click(chip('1d #9'))
    expect(await screen.findByText(/This count was not found/)).toBeInTheDocument()
    expect(chip('1d #9')).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(chip('Plan 99999999999999999999'))
    expect(await screen.findByText(/This plan was not found/)).toBeInTheDocument()
    // One look for the chip's name, one for the press.
    expect(calls).toHaveLength(2)
  })

  it('leaves the chart alone for a gap or count of an unwatched market', async () => {
    const gap = fixtureGap({ id: 7, instrument: 'SI@cme-continuous' })
    const detail = fixtureDetail(scenario)
    fakeApi({
      'GET /gaps?id=7&hidden=all&source=all': [200, { gaps: [gap], total: 1 }],
      [path]: [
        200,
        { ...detail, scenario: { ...detail.scenario, instrument: 'SI@cme-continuous' } },
      ],
    })
    await open(`See [gap 7] and [scenario ${ID}].`)
    await userEvent.click(chip('Gap 7'))
    expect(await screen.findByText(/This gap's market is not on the watchlist/)).toBeVisible()
    await userEvent.click(screen.getByRole('button', { name: /[Cc]ount.*, show on the chart$/ }))
    expect(await screen.findByText(/This count's market is not on the watchlist/)).toBeVisible()
    expect(useUi.getState()).toMatchObject({
      instrument: 'BTC@cme-continuous',
      selection: null,
    })
  })

  it('names the market of a count that is not the chart’s', async () => {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
    await open(
      '[scenario btcusdt-binance-spot-1d-000001] and [scenario btcusdt-bybit-perp-1d-000001]',
    )
    expect(chip('1d #1')).toBeInTheDocument()
    expect(chip('BTCUSDT Bybit perp 1d #1')).toBeInTheDocument()
  })

  it('names a gap by its day and a count by its place, once they are known', async () => {
    const gap = fixtureGap({ id: 4512, formed_at: '2026-12-17T22:00:00Z' })
    fakeApi({
      'GET /gaps?id=4512&hidden=all&source=all': [200, { gaps: [gap], total: 1 }],
      [path]: [200, fixtureDetail(scenario)],
    })
    await open(`See [gap 4512] and [scenario ${ID}].`)
    expect(await screen.findByRole('button', { name: /^CME gap 1[78] Dec/ })).toBeInTheDocument()
    expect(
      await screen.findByRole('button', { name: /(Main count|Count \d+), 1 day/ }),
    ).toBeInTheDocument()
  })

  it('can be pressed again after a network error', async () => {
    let fail = true
    fakeApi({
      [path]: () => (fail ? [500, { detail: 'Boom' }] : [200, fixtureDetail(scenario)]),
    })
    await open(`See [scenario ${ID}].`)
    const button = screen.getByRole('button', { name: /, show on the chart$/ })
    await userEvent.click(button)
    expect(await screen.findByText('Boom')).toBeInTheDocument()
    fail = false
    await act(() => userEvent.click(button))
    await waitFor(() => expect(useUi.getState().selection).not.toBeNull())
  })
})
