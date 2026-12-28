import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Outlet } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { BacktestScreen } from '@/features/backtests/BacktestScreen'
import { TERM_TEXTS } from '@/features/help/termTexts'
import { rText, type BacktestReport, type CurveTrades } from '@/lib/backtests'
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
      if (within(table).queryByRole('columnheader', { name: 'Cases' })) continue
      for (const cell of table.querySelectorAll('td')) {
        const text = cell.textContent ?? ''
        if (/^\d+(\.\d+)?%/.test(text)) expect(text).toMatch(/[\d,]+ cases?/)
      }
    }
    expect(screen.getByText(/of 22 closed trades \(few\)/)).toBeInTheDocument()
    expect(container.textContent!.toLowerCase()).not.toContain('probability')
  })

  it('gives each chart an alternative in words', async () => {
    await show(oneYearReport())
    expect(screen.getByRole('img', { name: /Running total in times the risk/ })).toHaveTextContent(
      'closed trades: ends at',
    )
    expect(
      screen.getByRole('columnheader', { name: /^Result in year, ×\srisk$/ }),
    ).toBeInTheDocument()
  })

  it('says that the whole run is in the test years', async () => {
    await show(oneYearReport())
    expect(screen.getByText(/All of this run lies in the test years/)).toBeInTheDocument()
  })

  it('says that a version 1 report has no likelihood section', async () => {
    await show(versionOneReport())
    expect(screen.getByText(/This report was made before this was recorded/)).toBeInTheDocument()
  })

  it('counts the setups, the plans first and then the most frequent', async () => {
    const report = oneYearReport()
    report.setups = {
      reward_to_risk: 40,
      stop_side: 2,
      planned: 3,
      stop_invalid: 4,
      below_min_order: 1,
      liquidation_infeasible: 1,
      invalid_input: 1,
      stop_wrong_side: 1,
      a_reason_from_later: 7,
      confidence: 5,
      no_equity: 8,
    }
    await show(report)
    expect(screen.getByText(/A setup is a trade that a wave count offered/)).toHaveTextContent(
      'Each is counted once, by how it ended, in the period in which it was first seen. At the start and end of a run, “Became a plan” can therefore differ from the number of plans.',
    )
    const table = screen.getByRole('table', { name: 'Setups by what became of them' })
    expect(
      within(table)
        .getAllByRole('row')
        .slice(1)
        .map((row) => row.textContent),
    ).toEqual([
      'Became a plan3',
      'First target too close for the risk40',
      'No account equity to size it with8',
      'Another reason7',
      'No valid stop6',
      'Share of the ranking below the minimum5',
      'Could not be sized4',
    ])
  })

  // The API sends null for a report from before they were counted.
  it.each([null, undefined])('has no setups section when they are %s', async (setups) => {
    await show({ ...versionOneReport(), setups })
    expect(
      screen.queryByRole('heading', { name: 'What became of the setups' }),
    ).not.toBeInTheDocument()
  })

  it('says why there are no plans', async () => {
    await show(noPlansReport(), emptyCurve())
    const first = screen.getByRole('heading', { name: 'Read this first' }).parentElement!
    expect(within(first).getByText(/No plans were made in this run/)).toBeInTheDocument()
    expect(screen.getByText(/No closed trades, so there is no curve\./)).toBeInTheDocument()
  })

  it('shows no totals without a closed trade', async () => {
    const report = oneYearReport()
    report.plans.all = fixtureStats([], { plans: 4, expired: 4 })
    await show(report, emptyCurve())
    expect(screen.getByText('No trade was closed, so there are no rates.')).toBeInTheDocument()
    expect(screen.getByText('Result in dollars').closest('dt')!.parentElement).toHaveTextContent(
      '—',
    )
  })
  it('runs the curve on to trades that closed after the range ended', async () => {
    const curve = oneYearCurve()
    const n = curve.r.length
    curve.exit_at[n - 1] = Date.parse('2027-02-10T12:00:00Z') / 1000
    await show(oneYearReport(), curve)
    const slider = await screen.findByRole('slider', { name: 'Trade on the curve' })
    expect(slider).toHaveAttribute('aria-valuetext', expect.stringMatching(/^10 Feb 2027: /))
    expect(screen.getByRole('img', { name: /Running total in times the risk/ })).toHaveTextContent(
      '1 trade closed after the run’s range ended.',
    )
    // The axis reaches the late exit: the range ends inside the plot, and the line ends at its edge.
    const chart = screen.getByRole('img', { name: /Running total in times the risk/ })
    const plot = chart.querySelector('rect[fill="transparent"]')!
    const width = Number(plot.getAttribute('width'))
    const marker = screen.getByText('range ends').previousElementSibling!
    expect(Number(marker.getAttribute('x1'))).toBeLessThan(width - 1)
    const drawn = [...chart.querySelectorAll('path.stroke-foreground')]
    const end = drawn.at(-1)!.getAttribute('d')!.split(/[ML]/).at(-1)!
    expect(Number(end.split(',')[0])).toBeCloseTo(width, 1)
    // The pointer at the right edge reads the late trade.
    fireEvent.pointerMove(plot, { clientX: 0 })
    fireEvent.pointerMove(plot, { clientX: width })
    expect(slider).toHaveAttribute('aria-valuetext', expect.stringMatching(/^10 Feb 2027: /))
    expect(screen.getByRole('rowheader', { name: /^Year 2027/ })).toBeInTheDocument()
    // By keyboard: to the first trade, and back to the late one.
    act(() => slider.focus())
    await userEvent.keyboard('{Home}')
    expect(slider).toHaveAttribute('aria-valuenow', '1')
    await userEvent.keyboard('{End}')
    expect(slider).toHaveAttribute('aria-valuenow', String(n))
  })

  it('counts as won the trades that reached target 1, a small loss after costs included', async () => {
    const report = oneYearReport()
    // Two reached the target, one of them ended just below zero after its costs.
    report.plans.all = fixtureStats([2, -0.02, -1, -1], {
      wins: 2,
      losses: 2,
      win_rate: 0.5,
      avg_win_r: 0.99,
      avg_loss_r: -1,
    })
    await show(report)
    const tiles = screen
      .getAllByText('Share won')
      .flatMap((e) => e.closest('dt')?.parentElement ?? [])
    expect(tiles[0]).toHaveTextContent('50%')
    expect(screen.getByText('Average win').closest('dt')!.parentElement).toHaveTextContent(
      '2 reached target 1',
    )
    expect(screen.getByText('Average loss').closest('dt')!.parentElement).toHaveTextContent(
      '2 hit the stop',
    )
    expect(
      screen.getByText(/Share won: of the closed trades, those that reached target 1 before/),
    ).toHaveTextContent('Win / loss: the average result of those, and of the trades that hit')
    expect(screen.queryByText(/ended in profit/)).not.toBeInTheDocument()
    expect(TERM_TEXTS.won.hint).toBe(
      'Of all closed trades, the share that reached target 1 before the stop.',
    )
    expect(TERM_TEXTS.won.more).toContain('can, rarely, still end with a small loss')
    expect(TERM_TEXTS['money-result'].more).toContain(
      'Trades that ran at the same time are all counted, even if one account could not have held them all.',
    )
  })

  it('heads the plans table in short, with the full names still read out', async () => {
    await show(oneYearReport())
    expect(screen.getByText(/^Results in × risk \(times what a trade risked\)/)).toBeInTheDocument()
    const table = screen.getByRole('table', { name: 'Plans by group' })
    const head = within(table).getByRole('columnheader', { name: /^Result per plan, ×\srisk/ })
    expect(within(head).getByText('Per plan')).toHaveAttribute('aria-hidden')
  })

  it('says of an empty choice how to see the other trades', async () => {
    // No trade is left once a candle length is picked.
    await show(oneYearReport(), emptyCurve())
    const curve = screen.getByRole('region', { name: 'Running total over time' })
    within(curve).getByRole('combobox', { name: 'Candle length' }).focus()
    await userEvent.keyboard('{Enter}')
    await userEvent.click(screen.getByRole('option', { name: '1h' }))
    expect(
      screen.getByText('No closed trades for this choice. Choose “All” to see the others.'),
    ).toBeInTheDocument()
    expect(screen.queryByText(/Test a longer range/)).not.toBeInTheDocument()
  })

  it('says what was missing where no plan could be made, and that the past is no forecast', async () => {
    const report = oneYearReport()
    report.coverage[0]!.closes_without_basis = 1180
    await show(report)
    expect(
      screen.getByText(
        /1,180 of 11,000 candle closes had no recent price from both markets, so no plan could be made there\./,
      ),
    ).toBeInTheDocument()
    expect(screen.getByText(/It does not say what comes next\./)).toBeInTheDocument()
  })

  it('shows the average per closed trade beside the expectancy per plan', async () => {
    const report = oneYearReport()
    await show(report)
    const tile = screen.getByText('Average result').closest('dt')!.parentElement!
    expect(tile).toHaveTextContent(rText(report.plans.all.avg_r))
    expect(screen.getAllByRole('columnheader', { name: /^Average result, ×\srisk/ })).toHaveLength(
      1,
    )
  })
})
