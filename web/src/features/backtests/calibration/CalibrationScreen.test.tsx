import type { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { Outlet, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CalibrationScreen } from '@/features/backtests/calibration/CalibrationScreen'
import { afterUndo } from '@/features/backtests/calibration/texts'
import { seedBacktests } from '@/test/backtestFixtures'
import {
  fixtureChange,
  fixtureFit,
  fixtureHistory,
  inForce,
  seedCalibration,
  stale,
} from '@/test/calibrationFixtures'
import { analysisSettings } from '@/test/settingsFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

let location = ''
function Spy() {
  const l = useLocation()
  useEffect(() => {
    location = l.pathname
  }, [l])
  return <Outlet />
}

function show(seed: (c: QueryClient) => void) {
  return render(
    <Providers
      path="/backtests/calibration"
      seed={seed}
      screens={[
        { path: 'backtests', element: <p>backtests</p> },
        { path: 'backtests/calibration', element: <CalibrationScreen /> },
      ]}
    >
      <Spy />
    </Providers>,
  )
}

const admin = (seeds: Parameters<typeof seedCalibration>[1]) => (c: QueryClient) => {
  seedBacktests(c, { role: 'admin' })
  seedCalibration(c, seeds)
}

describe('CalibrationScreen', () => {
  it('sends a trader away without asking for anything', async () => {
    const calls = fakeApi({})
    show((c) => seedBacktests(c, { role: 'trader' }))
    expect(await screen.findByText('backtests')).toBeInTheDocument()
    expect(location).toBe('/backtests')
    expect(calls).toEqual([])
  })

  it('says that nothing is in force', () => {
    show(admin({}))
    expect(screen.getByText(/None. Members see only the share of the ranking/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Undo the last change' })).toBeNull()
  })

  it('shows what is in force, the fits and the history', () => {
    show(admin({ calibration: inForce(), history: fixtureHistory(), fits: [fixtureFit()] }))
    expect(screen.getByText(/Fitted on backtest #7/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Fit #3 on backtest #7' })).toBeInTheDocument()
    expect(
      within(screen.getByRole('list', { name: 'Changes' })).getAllByRole('listitem'),
    ).toHaveLength(2)
  })

  it('says why a calibration is no longer valid', () => {
    show(admin({ calibration: stale(), history: fixtureHistory() }))
    expect(screen.getByText(/No longer valid/)).toBeInTheDocument()
    expect(screen.getByText('engine version: 0.4.0 → 0.4.1')).toBeInTheDocument()
  })

  it.each([false, true])('undoes the newest change (keep weights: %s)', async (keep) => {
    const calls = fakeApi({
      'POST /calibration/revert': [200, {}],
      'GET /analysis-settings': [200, analysisSettings],
      'GET /calibration': [200, inForce()],
      'GET /calibration/history': [200, { changes: fixtureHistory() }],
      'GET /calibration/fits': [200, { fits: [] }],
    })
    show(admin({ calibration: inForce(), history: fixtureHistory() }))
    await userEvent.click(screen.getByRole('button', { name: 'Undo the last change' }))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('The guideline weights go back too')
    if (keep) {
      await userEvent.click(within(dialog).getByRole('switch'))
      await vi.waitFor(() =>
        expect(within(dialog).getByRole('button', { name: 'Undo for everyone' })).toBeEnabled(),
      )
    }
    await userEvent.click(within(dialog).getByRole('button', { name: 'Undo for everyone' }))
    await vi.waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { expected_current: 12, keep_weights: keep },
    ])
  })
  it('says that kept weights stay, and what that does to the calibration that returns', async () => {
    fakeApi({
      'GET /analysis-settings': [
        200,
        {
          ...analysisSettings,
          waves: { ...analysisSettings.waves, guideline_weights: { momentum: 2 } },
        },
      ],
    })
    show(admin({ calibration: inForce(), history: fixtureHistory() }))
    await userEvent.click(screen.getByRole('button', { name: 'Undo the last change' }))
    const dialog = screen.getByRole('alertdialog')
    await userEvent.click(within(dialog).getByRole('switch'))
    expect(dialog).not.toHaveTextContent('go back too')
    expect(within(dialog).queryByRole('table')).toBeNull()
    expect(dialog).toHaveTextContent('The guideline weights stay as they are.')
    expect(await within(dialog).findByText(/it will show no figure until they match/)).toBeVisible()
  })

  // Newest first: the curves of fit 3, the same fit with its weights, and that undone.
  const undoneOnce = () => [
    fixtureChange({ id: 3, kind: 'reverted', undoes_id: 2, applied_at: '2026-12-06T12:00:00Z' }),
    fixtureChange({
      id: 2,
      applied_at: '2026-12-05T12:00:00Z',
      weights_after: { momentum: 2 },
    }),
    fixtureChange({ id: 1, applied_at: '2026-12-01T12:00:00Z' }),
  ]

  it('follows earlier undos to the calibration that returns', () => {
    const undoneTwice = [
      fixtureChange({ id: 4, kind: 'reverted', undoes_id: 3, applied_at: '2026-12-07T12:00:00Z' }),
      ...undoneOnce(),
    ]
    expect(afterUndo(undoneTwice)).toBe('The calibration applied on 1 Dec 2026 comes back.')
  })

  it('does not warn about kept weights that match the calibration after an undo', async () => {
    fakeApi({ 'GET /analysis-settings': [200, analysisSettings] })
    const history = [
      fixtureChange({ id: 4, fit_id: 5, applied_at: '2026-12-07T12:00:00Z' }),
      ...undoneOnce(),
    ]
    show(admin({ calibration: { ...inForce(), latest_change_id: 4 }, history }))
    await userEvent.click(screen.getByRole('button', { name: 'Undo the last change' }))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('applied on 1 Dec 2026 comes back')
    await userEvent.click(within(dialog).getByRole('switch'))
    await vi.waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Undo for everyone' })).toBeEnabled(),
    )
    expect(dialog).not.toHaveTextContent('until they match')
  })

  it('does not undo with kept weights before they are read', async () => {
    fakeApi({ 'GET /analysis-settings': () => new Promise<never>(() => {}) })
    show(admin({ calibration: inForce(), history: fixtureHistory() }))
    await userEvent.click(screen.getByRole('button', { name: 'Undo the last change' }))
    const dialog = screen.getByRole('alertdialog')
    await userEvent.click(within(dialog).getByRole('switch'))
    expect(dialog).toHaveTextContent('Reading them…')
    expect(within(dialog).getByRole('button', { name: 'Undo for everyone' })).toBeDisabled()
  })

  it.each(['Cancel', 'Escape'])('gives the focus back after %s', async (how) => {
    fakeApi({})
    show(admin({ calibration: inForce(), history: fixtureHistory() }))
    const opener = screen.getByRole('button', { name: 'Undo the last change' })
    await userEvent.click(opener)
    if (how === 'Escape') await userEvent.keyboard('{Escape}')
    else await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    await vi.waitFor(() => expect(opener).toHaveFocus())
  })

  it('names the earlier date when the same fit was applied twice', () => {
    const [newest, older] = fixtureHistory()
    expect(afterUndo([newest!, { ...older!, fit_id: newest!.fit_id }])).toBe(
      'The calibration applied on 12 Dec 2026 comes back.',
    )
  })
})
