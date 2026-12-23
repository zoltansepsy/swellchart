import type { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { useEffect } from 'react'
import { Outlet, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CalibrationScreen } from '@/features/backtests/calibration/CalibrationScreen'
import { seedBacktests } from '@/test/backtestFixtures'
import {
  fixtureFit,
  fixtureHistory,
  inForce,
  seedCalibration,
  stale,
} from '@/test/calibrationFixtures'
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
    expect(screen.getByText(/None. Members see only the relative likelihood/)).toBeInTheDocument()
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
      'GET /calibration': [200, inForce()],
      'GET /calibration/history': [200, { changes: fixtureHistory() }],
      'GET /calibration/fits': [200, { fits: [] }],
    })
    show(admin({ calibration: inForce(), history: fixtureHistory() }))
    await userEvent.click(screen.getByRole('button', { name: 'Undo the last change' }))
    const dialog = screen.getByRole('alertdialog')
    expect(dialog).toHaveTextContent('The guideline weights go back too')
    if (keep) await userEvent.click(within(dialog).getByRole('switch'))
    await userEvent.click(within(dialog).getByRole('button', { name: 'Undo for everyone' }))
    await vi.waitFor(() => expect(screen.queryByRole('alertdialog')).toBeNull())
    expect(calls.filter((c) => c.method === 'POST').map((c) => c.body)).toEqual([
      { expected_current: 12, keep_weights: keep },
    ])
  })
})
