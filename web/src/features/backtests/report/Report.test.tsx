import { render, screen, within } from '@testing-library/react'
import { Outlet } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BacktestScreen } from '@/features/backtests/BacktestScreen'
import type { BacktestReport, CurveTrades } from '@/lib/backtests'
import {
  emptyCurve,
  fixtureRun,
  fixtureStats,
  noPlansReport,
  oneYearCurve,
  oneYearReport,
  seedBacktests,
  versionOneReport,
} from '@/test/backtestFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(() => {
  resetStores()
  fakeApi({})
  // jsdom lays nothing out, and a chart without a width draws nothing.
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function show(report: BacktestReport, curve: CurveTrades = oneYearCurve()) {
  const run = fixtureRun({ report })
  const view = render(
    <Providers
      path={`/backtests/${run.id}`}
      seed={(c) => seedBacktests(c, { run, curve })}
      screens={[{ path: 'backtests/:id', element: <BacktestScreen /> }]}
    >
      <Outlet />
    </Providers>,
  )
  // The report's code is loaded on demand, which is slow on a busy machine.
  await screen.findByRole('heading', { name: 'Key figures' }, { timeout: 20_000 })
  return view
}

describe('the report', { timeout: 30_000 }, () => {
  it('puts a sample size beside every rate and never says probability', async () => {
    const { container } = await show(oneYearReport())
    const tables = screen.getAllByRole('table')
    expect(tables.length).toBeGreaterThan(2)
    for (const table of tables) {
      // A table that lists the sample size in its own column needs none inside the cell.
      if (within(table).queryByRole('columnheader', { name: 'n' })) continue
      for (const cell of table.querySelectorAll('td')) {
        const text = cell.textContent ?? ''
        if (/^\d+(\.\d+)?%/.test(text)) expect(text).toMatch(/n [\d,]+/)
      }
    }
    expect(screen.getByText(/n 22 closed trades \(few\)/)).toBeInTheDocument()
    expect(container.textContent!.toLowerCase()).not.toContain('probability')
  })

  it('gives each chart an alternative in words', async () => {
    await show(oneYearReport())
    expect(screen.getByRole('img', { name: /Running total of R/ })).toHaveTextContent(
      'closed trades: ends at',
    )
    expect(screen.getByRole('columnheader', { name: 'R in the year' })).toBeInTheDocument()
  })

  it('says that the whole run is in the test years', async () => {
    await show(oneYearReport())
    expect(screen.getByText(/All of this run lies in the test years/)).toBeInTheDocument()
  })

  it('says that a version 1 report has no likelihood section', async () => {
    await show(versionOneReport())
    expect(screen.getByText(/This report was made before this was recorded/)).toBeInTheDocument()
  })

  it('says why there are no plans', async () => {
    await show(noPlansReport(), emptyCurve())
    const first = screen.getByRole('heading', { name: 'Read this first' }).parentElement!
    expect(within(first).getByText(/No plans were made in this run/)).toBeInTheDocument()
    expect(screen.getByText('No closed trades, so there is no curve.')).toBeInTheDocument()
  })

  it('shows no totals without a closed trade', async () => {
    const report = oneYearReport()
    report.plans.all = fixtureStats([], { plans: 4, expired: 4 })
    await show(report, emptyCurve())
    expect(screen.getByText('No trade was closed, so there are no rates.')).toBeInTheDocument()
    expect(screen.getByText('Result').parentElement).toHaveTextContent('—')
  })
})
