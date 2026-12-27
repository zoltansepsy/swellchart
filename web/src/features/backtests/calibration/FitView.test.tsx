import type { QueryClient } from '@tanstack/react-query'
import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Outlet } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CalibrationScreen } from '@/features/backtests/calibration/CalibrationScreen'
import { FitOnRun } from '@/features/backtests/calibration/FitOnRun'
import { settingsKeys } from '@/features/settings/queries'
import type { FitDetail } from '@/lib/calibration'
import { fixtureRun, seedBacktests } from '@/test/backtestFixtures'
import { analysisSettings } from '@/test/settingsFixtures'
import {
  fixtureDetailOf,
  fixtureFitReport,
  fixtureSet,
  inForce,
  notEnoughReport,
  seedCalibration,
  tunedReport,
} from '@/test/calibrationFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function show(detail: FitDetail, seed?: (c: QueryClient) => void) {
  return render(
    <Providers
      path={`/backtests/calibration/${detail.id}`}
      seed={(c) => {
        seedBacktests(c, { role: 'admin', run: fixtureRun() })
        seedCalibration(c, { calibration: inForce(), detail })
        seed?.(c)
      }}
      screens={[{ path: 'backtests/calibration/:fitId', element: <CalibrationScreen /> }]}
    >
      <Outlet />
    </Providers>,
  )
}

const applyCurves = () => screen.getByRole('button', { name: 'Apply these curves…' })
const applyWeights = () =>
  screen.getByRole('button', { name: 'Apply these curves and the tuned weights…' })

describe('a fit', () => {
  it('shows the verdict, the sample and what was left out', () => {
    show(fixtureDetailOf(fixtureFitReport()))
    const curves = screen.getByRole('region', { name: 'Curves as replayed' })
    expect(curves).toHaveTextContent('2,140 cases')
    expect(curves).toHaveTextContent(/closer to what happened than always saying/)
    expect(curves).toHaveTextContent(/Left out of the whole run on 1h: 210 counts/)
    expect(curves).toHaveTextContent('Plans: no curve.')
    expect(screen.getByText(/Price decided 640 counts only after/)).toBeInTheDocument()
    expect(document.body.textContent).not.toContain('invalidated')
  })

  it('calls out a timeframe with many undecided counts', () => {
    const report = fixtureFitReport()
    report.excluded.counts!['1w'] = { unresolved: 400 }
    show(fixtureDetailOf(report))
    expect(
      screen.getByText(/On 1 week candles, price had not decided 400 counts/),
    ).toBeInTheDocument()
  })

  it('advises against a worse verdict, before the button', () => {
    show(fixtureDetailOf(fixtureFitReport({ replayed: fixtureSet('replayed', 'worse') })))
    expect(screen.getAllByText(/Applying it is not advised/).length).toBeGreaterThan(0)
    expect(applyCurves()).toBeEnabled()
  })

  it('says why a button is off', () => {
    show(fixtureDetailOf(notEnoughReport()))
    expect(applyCurves()).toBeDisabled()
    expect(applyCurves()).toHaveAccessibleDescription(/This fit has no curve/)
  })

  it('marks the rescored curves', () => {
    show(fixtureDetailOf(tunedReport()))
    const rescored = screen.getByRole('region', { name: 'Curves with the tuned weights' })
    expect(rescored).toHaveTextContent('rescored')
    expect(rescored).toHaveTextContent('Rescored, not replayed')
    expect(screen.getByText(/2 earlier fits already looked/)).toBeInTheDocument()
  })

  it.each([
    ['curves', applyCurves, false],
    ['weights', applyWeights, true],
  ])('applies the %s with what was in force when asked, once', async (_, button, weights) => {
    const calls = fakeApi({
      'GET /analysis-settings': [200, analysisSettings],
      'POST /calibration/fits/3/apply': [200, {}],
      'GET /calibration': [200, inForce()],
      'GET /calibration/history': [200, { changes: [] }],
    })
    show(fixtureDetailOf(tunedReport()))
    await userEvent.click(button())
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('n ')
    await vi.waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Apply for everyone' })).toBeEnabled(),
    )
    await userEvent.dblClick(within(dialog).getByRole('button', { name: 'Apply for everyone' }))
    await vi.waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { weights, expected_current: 12 },
    ])
  })

  const inForceWith = (weights: Record<string, number>) => ({
    ...analysisSettings,
    waves: { ...analysisSettings.waves, guideline_weights: weights },
  })

  it("shows the weights in force, not the run's, and every one that changes", async () => {
    fakeApi({ 'GET /analysis-settings': [200, inForceWith({ channel: 2, momentum: 3 })] })
    // The run had no weights, and the cached settings say there are none.
    show(fixtureDetailOf(tunedReport()), (c) =>
      c.setQueryData(settingsKeys.analysis, inForceWith({})),
    )
    await userEvent.click(applyWeights())
    const dialog = screen.getByRole('alertdialog')
    const momentum = await within(dialog).findByRole('row', { name: /Momentum agrees/ })
    expect(momentum).toHaveTextContent('Momentum agrees32')
    // The tuned set does not name it, so it goes back to 1.
    expect(within(dialog).getByRole('row', { name: /Stays inside its channel/ })).toHaveTextContent(
      'Stays inside its channel21',
    )
  })

  it('says that nothing changes when the tuned weights are already in force', async () => {
    const report = tunedReport()
    fakeApi({ 'GET /analysis-settings': [200, inForceWith(report.tuning!.weights_tuned!)] })
    show(fixtureDetailOf(report))
    await userEvent.click(applyWeights())
    const dialog = screen.getByRole('alertdialog')
    expect(await within(dialog).findByText(/no weight changes/)).toBeInTheDocument()
    expect(dialog).not.toHaveTextContent('change for everyone')
    expect(dialog).not.toHaveTextContent('next bar close')
  })

  it('puts the weight changes first and gives the focus back on Cancel', async () => {
    fakeApi({ 'GET /analysis-settings': [200, inForceWith({})] })
    show(fixtureDetailOf(tunedReport()))
    const opener = applyWeights()
    await userEvent.click(opener)
    const dialog = screen.getByRole('alertdialog')
    const table = await within(dialog).findByRole('table')
    const intro = within(dialog).getByText(/Every member sees a measured figure/)
    expect(table.compareDocumentPosition(intro)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await vi.waitFor(() => expect(opener).toHaveFocus())
  })

  it('cannot apply tuned weights before those in force are read', async () => {
    fakeApi({ 'GET /analysis-settings': () => new Promise<never>(() => {}) })
    show(fixtureDetailOf(tunedReport()))
    await userEvent.click(applyWeights())
    expect(screen.getByRole('button', { name: 'Apply for everyone' })).toBeDisabled()
    expect(screen.getByRole('alertdialog')).toHaveTextContent('Reading the guideline weights')
  })

  it('promises figures only where there is a curve', async () => {
    fakeApi({})
    show(fixtureDetailOf(fixtureFitReport()))
    await userEvent.click(applyCurves())
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('share of the ranking of counts.')
    expect(dialog).toHaveTextContent('Plans get no figure. 64 plans were made')
    expect(dialog).not.toHaveTextContent(/n \d[\d,]* plans/)
  })

  it('draws the curve in steps, at the midpoint between two blocks', () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(480)
    const report = fixtureFitReport()
    // Gaps between the blocks, as a fit leaves them: the step belongs in the middle of each.
    for (const curve of report.replayed.curves) {
      curve.blocks = curve.blocks.map((b) => ({ ...b, high: b.high - 0.02 }))
    }
    show(fixtureDetailOf(report))
    const d = screen.getAllByTestId('curve')[0]!.getAttribute('d')!
    const points = d
      .split(/[ML]/)
      .filter(Boolean)
      .map((p) => p.split(',').map(Number))
    // Each block ends where the next begins: no sloping piece between them.
    for (let i = 2; i < points.length; i += 2) expect(points[i]![0]).toBe(points[i - 1]![0])
    vi.restoreAllMocks()
  })

  it('keeps the dialog open when the calibration has moved on', async () => {
    fakeApi({
      'POST /calibration/fits/3/apply': [409, { detail: 'The calibration changed' }],
      'GET /calibration': [200, inForce()],
      'GET /calibration/history': [200, { changes: [] }],
    })
    show(fixtureDetailOf(fixtureFitReport()))
    await userEvent.click(applyCurves())
    const apply = screen.getByRole('button', { name: 'Apply for everyone' })
    await userEvent.click(apply)
    expect(await screen.findByRole('alert')).toHaveTextContent('Close this and look again.')
    expect(apply).toBeDisabled()
  })
})

describe('fitting from a run', () => {
  const on = (run = fixtureRun()) =>
    render(
      <Providers
        seed={(c) => {
          seedBacktests(c, { role: 'admin' })
          seedCalibration(c, {})
        }}
      >
        <FitOnRun run={run} />
      </Providers>,
    )

  it('has nothing to fit on a run that starts in the test years', () => {
    on(fixtureRun({ start: '2025-12-22' }))
    expect(screen.getByText(/there is nothing to fit on/)).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('sends one request for two clicks in one tick', async () => {
    const calls = fakeApi({
      'POST /calibration/fits': [201, {}],
      'GET /calibration/fits': [200, { fits: [] }],
    })
    on()
    const button = screen.getByRole('button', { name: 'Fit a calibration' })
    act(() => {
      button.click()
      button.click()
    })
    await vi.waitFor(() => expect(calls.some((c) => c.method === 'GET')).toBe(true))
    expect(calls.filter((c) => c.method === 'POST')).toHaveLength(1)
  })

  it('offers a fit without tuning when the run cannot be tuned on', async () => {
    const calls = fakeApi({
      'POST /calibration/fits': ({ body }) =>
        (body as { tune: boolean }).tune
          ? [409, { detail: 'This run has no scoring data: fit it without tuning' }]
          : [201, {}],
      'GET /calibration/fits': [200, { fits: [] }],
    })
    on()
    await userEvent.click(screen.getByRole('button', { name: 'Fit a calibration' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Fit without tuning' }))
    await vi.waitFor(() =>
      expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
        { backtest_id: 7, tune: true },
        { backtest_id: 7, tune: false },
      ]),
    )
  })
})
