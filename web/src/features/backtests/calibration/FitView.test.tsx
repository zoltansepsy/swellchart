import type { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Outlet } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CalibrationScreen } from '@/features/backtests/calibration/CalibrationScreen'
import { FitOnRun } from '@/features/backtests/calibration/FitOnRun'
import type { FitDetail } from '@/lib/calibration'
import { fixtureRun, seedBacktests } from '@/test/backtestFixtures'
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
    expect(curves).toHaveTextContent('n 2,140')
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
    expect(screen.getByText(/On 1w, price had not decided 400 counts/)).toBeInTheDocument()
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
      'POST /calibration/fits/3/apply': [200, {}],
      'GET /calibration': [200, inForce()],
      'GET /calibration/history': [200, { changes: [] }],
    })
    show(fixtureDetailOf(tunedReport()))
    await userEvent.click(button())
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('n ')
    await userEvent.dblClick(within(dialog).getByRole('button', { name: 'Apply for everyone' }))
    await vi.waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { weights, expected_current: 12 },
    ])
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
