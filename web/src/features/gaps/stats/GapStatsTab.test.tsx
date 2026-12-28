import { QueryClient } from '@tanstack/react-query'
import { act, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Outlet, useNavigate } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { gapKeys } from '@/features/gaps/api'
import { GapStatsTab } from '@/features/gaps/stats/GapStatsTab'
import { populationsFor, statsQuery } from '@/features/gaps/stats/model'
import { gapMarketsFor } from '@/features/gaps/settings'
import { ApiError } from '@/lib/api'
import { gapStatsPath } from '@/lib/gaps'
import { DEFAULT_VIEWPORT, setViewport } from '@/test/media'
import { fakeApi } from '@/test/fakeApi'
import { instruments, resetStores } from '@/test/fixtures'
import {
  fixtureGap,
  fixtureReconciliation,
  fixtureStats,
  gapPage,
  seedGapQueries,
} from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { seedError } from '@/test/seed'
import { analysisDefaults } from '@/test/settingsFixtures'
import { useUi } from '@/stores/ui'
import { normalizeStatsQuery } from '@/features/gaps/api'
import { useEffect } from 'react'

beforeEach(resetStores)
afterEach(() => {
  vi.unstubAllGlobals()
  act(() => setViewport(DEFAULT_VIEWPORT))
})

// jsdom has no layout: the chart needs a width to draw.
beforeEach(() => {
  vi.stubGlobal(
    'ResizeObserver',
    class {
      cb: ResizeObserverCallback
      constructor(cb: ResizeObserverCallback) {
        this.cb = cb
      }
      observe() {
        this.cb([{ contentRect: { width: 640 } } as ResizeObserverEntry], this as never)
      }
      disconnect() {}
      unobserve() {}
    },
  )
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, value: 640 })
})

const markets = gapMarketsFor(instruments, analysisDefaults)
const session = populationsFor('BTC@cme-continuous', markets)[0]!

function renderTab(seed?: (c: QueryClient) => void, path = '/gaps?tab=stats') {
  return render(
    <Providers
      path={path}
      screens={[{ path: 'gaps', element: <GapStatsTab /> }]}
      seed={(c) => {
        seedGapQueries(c)
        seed?.(c)
      }}
    >
      <Outlet />
    </Providers>,
  )
}

describe('GapStatsTab', () => {
  it('shows the fill-rate table with sample sizes and the untracked note', async () => {
    renderTab()
    expect(await screen.findByText(/Kaplan–Meier fill rates/)).toBeInTheDocument()
    expect(screen.getByText('412')).toBeInTheDocument()
    expect(screen.getByText('31%')).toBeInTheDocument()
    // Under each rate, the gaps it rests on: 128 filled + 281 followed past 24 h.
    expect(screen.getByText('409 cases')).toBeInTheDocument()
    expect(screen.getByText('+7 not tracked yet')).toBeInTheDocument()
    expect(screen.getByText('7 gaps are not tracked yet and are left out.')).toBeInTheDocument()
    expect(
      screen.getByText(/Fill-rate figures that circulate online are unverified/),
    ).toBeInTheDocument()
    expect(screen.getByText('2.1 days')).toBeInTheDocument()
  })

  it('shows every figure under its name on a phone, in cards', async () => {
    act(() => setViewport({ width: 390, height: 844, coarse: true }))
    renderTab()
    await screen.findByText('Gaps followed')
    expect(screen.queryByRole('table')).toBeNull()
    const figure = (name: string) => screen.getByText(name, { selector: 'dt' }).nextElementSibling
    expect(figure('Gaps followed')).toHaveTextContent('412 cases')
    expect(figure('Filled within 24 hours')).toHaveTextContent('31%')
    expect(figure('Filled within 24 hours')).toHaveTextContent('409 cases')
    expect(figure('Median time to fill')).toBeInTheDocument()
  })

  it('draws the survival curve with an accessible title and description', async () => {
    renderTab()
    const svg = await screen.findByRole('img', { name: /Share of gaps still open/ })
    expect(svg).toBeInTheDocument()
    expect(svg.querySelectorAll('path').length).toBeGreaterThan(0)
    expect(svg.querySelector('desc')?.textContent).toMatch(/Weekend and holiday gaps \(412 cases\)/)
  })

  it('requests the new stats when the split changes', async () => {
    const q = statsQuery('BTC@cme-continuous', session, 'direction')
    const calls = fakeApi({
      [`GET ${gapStatsPath(normalizeStatsQuery(q))}`]: [200, fixtureStats('direction')],
    })
    renderTab()
    await userEvent.click(await screen.findByRole('radio', { name: 'Direction' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.path).toContain('group_by=direction')
    expect((await screen.findAllByText('Down gaps')).length).toBeGreaterThan(0)
  })

  it('says when nothing is tracked', async () => {
    renderTab((c) =>
      c.setQueryData(gapKeys.stats(statsQuery('BTC@cme-continuous', session, 'none')), {
        ...fixtureStats('none'),
        groups: [],
      }),
    )
    expect(
      await screen.findByRole('heading', { name: 'No tracked gaps of this kind yet' }),
    ).toBeInTheDocument()
  })

  it('says so when every group is untracked, counting the untracked gaps', async () => {
    const base = fixtureStats('none')
    const empty = {
      ...base,
      untracked: 12,
      groups: [
        {
          ...base.groups[0]!,
          n: 0,
          filled: 0,
          open: 0,
          untracked: 12,
          median_seconds: null,
          curve: null,
          rates: base.groups[0]!.rates.map((r) => ({
            ...r,
            rate: null,
            filled: 0,
            censored: 0,
            beyond: 0,
          })),
        },
      ],
    }
    renderTab((c) =>
      c.setQueryData(gapKeys.stats(statsQuery('BTC@cme-continuous', session, 'none')), empty),
    )
    expect(
      await screen.findByRole('heading', { name: 'No tracked gaps of this kind yet' }),
    ).toBeInTheDocument()
    expect(screen.getByText('12 gaps are not tracked yet and are left out.')).toBeInTheDocument()
  })

  it('draws only the groups with tracked gaps, and keeps an untracked-only group in the table', async () => {
    const stats = fixtureStats('direction')
    const down = stats.groups[1]!
    stats.groups[0] = {
      ...stats.groups[0]!,
      n: 0,
      filled: 0,
      open: 0,
      untracked: 5,
      median_seconds: null,
      curve: null,
    }
    expect(down.n).toBeGreaterThan(0)
    renderTab((c) => {
      c.setQueryData(gapKeys.stats(statsQuery('BTC@cme-continuous', session, 'direction')), stats)
    }, '/gaps?tab=stats&split=direction')
    const svg = await screen.findByRole('img', { name: /Share of gaps still open/ })
    expect(svg.querySelector('desc')?.textContent).not.toMatch(/Up gaps/)
    expect(screen.getByText('+5 not tracked yet')).toBeInTheDocument()
  })

  it('shows "Not built yet" on a 501', async () => {
    renderTab((c) =>
      seedError(
        c,
        gapKeys.stats(statsQuery('BTC@cme-continuous', session, 'none')),
        new ApiError(501, 'Not built yet'),
      ),
    )
    expect(await screen.findByRole('alert')).toHaveTextContent(/not built yet/i)
  })

  it('shows the Bitcoin seed list under Bitcoin only', async () => {
    fakeApi({})
    renderTab(undefined, '/gaps?tab=stats&market=ES%40cme-continuous')
    await screen.findByRole('combobox', { name: 'Market' })
    expect(screen.queryByText('Agrees')).not.toBeInTheDocument()
    expect(screen.queryByRole('status', { name: /seed reconciliation/ })).not.toBeInTheDocument()
  })

  it('opens the market and type from the URL', async () => {
    const q = statsQuery(
      'ES@cme-continuous',
      populationsFor('ES@cme-continuous', markets)[1]!,
      'none',
    )
    const calls = fakeApi({
      [`GET ${gapStatsPath(normalizeStatsQuery(q))}`]: [200, fixtureStats('none')],
    })
    renderTab(undefined, '/gaps?tab=stats&market=ES%40cme-continuous&type=saturday')
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(screen.getByRole('combobox', { name: 'Gap type' })).toHaveTextContent(
      'Saturday pause gaps',
    )
  })
})

describe('the stats deep link and footer', () => {
  it('keeps a choice when the help panel opens and closes', async () => {
    let go: ReturnType<typeof useNavigate>
    function Go() {
      const navigate = useNavigate()
      useEffect(() => {
        go = navigate
      })
      return null
    }
    const url = '/gaps?tab=stats&split=direction'
    render(
      <Providers
        path={url}
        screens={[
          {
            path: 'gaps',
            element: (
              <>
                <GapStatsTab />
                <Go />
              </>
            ),
          },
        ]}
        seed={(c) => seedGapQueries(c)}
      >
        <Outlet />
      </Providers>,
    )
    const none = await screen.findByRole('radio', { name: 'None' })
    await userEvent.click(none)
    // What the panel does on a phone: an entry of its own, and back off it.
    await act(() => go(url, { state: { help: true } }))
    expect(none).toHaveAttribute('aria-checked', 'true')
    await act(() => go(-1))
    expect(none).toHaveAttribute('aria-checked', 'true')
  })

  it('applies a link that arrives while the tab is open', async () => {
    const es = statsQuery(
      'ES@cme-continuous',
      populationsFor('ES@cme-continuous', markets)[1]!,
      'none',
    )
    fakeApi({
      [`GET ${gapStatsPath(normalizeStatsQuery(es))}`]: [200, fixtureStats('none')],
    })
    function Go() {
      const navigate = useNavigate()
      return (
        <button
          onClick={() => void navigate('/gaps?tab=stats&market=ES%40cme-continuous&type=saturday')}
        >
          go
        </button>
      )
    }
    render(
      <Providers
        path="/gaps?tab=stats"
        screens={[
          {
            path: 'gaps',
            element: (
              <>
                <GapStatsTab />
                <Go />
              </>
            ),
          },
        ]}
        seed={(c) => seedGapQueries(c)}
      >
        <Outlet />
      </Providers>,
    )
    expect(await screen.findByRole('combobox', { name: 'Market' })).toHaveTextContent('Bitcoin')
    await userEvent.click(screen.getByRole('button', { name: 'go' }))
    await waitFor(() =>
      expect(screen.getByRole('combobox', { name: 'Gap type' })).toHaveTextContent(
        'Saturday pause gaps',
      ),
    )
    expect(screen.getByRole('combobox', { name: 'Market' })).toHaveTextContent('S&P 500')
  })

  it("shows only the population's markets in the fill-state footer", async () => {
    const stats = fixtureStats('none')
    stats.tracked_until = [
      { instrument: 'BTC@cme-continuous', tracked_until: '2026-12-22T06:30:00Z' },
      { instrument: 'ES@cme-continuous', tracked_until: '2026-12-22T06:31:00Z' },
    ]
    renderTab((c) =>
      c.setQueryData(gapKeys.stats(statsQuery('BTC@cme-continuous', session, 'none')), stats),
    )
    await screen.findAllByText(/Fill state as of/)
    expect(screen.getAllByText(/Fill state as of/)).toHaveLength(1)
  })
})

describe('Reconciliation', () => {
  it('does not point aria-controls at a row that is not there', async () => {
    renderTab()
    const button = (await screen.findAllByRole('button', { name: /^Details for the/ }))[0]!
    expect(button).not.toHaveAttribute('aria-controls')
    await userEvent.click(button)
    expect(button).toHaveAttribute('aria-controls')
  })

  it('says so when the week cannot be loaded', async () => {
    fakeApi({})
    renderTab()
    const buttons = await screen.findAllByRole('button', { name: /^Show gap of the / })
    await act(async () => {
      await userEvent.click(buttons[0]!)
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load that gap')
  })

  it('shows the summary, verdict words and a details disclosure', async () => {
    renderTab()
    const report = fixtureReconciliation()
    expect(await screen.findByRole('heading', { name: 'Seed list check' })).toBeInTheDocument()
    const summary = screen.getByRole('list', { name: 'Summary' })
    expect(within(summary).getByText('matched').parentElement).toHaveTextContent(
      String(report.summary.matched),
    )
    for (const word of ['Agrees', 'Disagrees', 'No verdict', 'Unmatched']) {
      expect(screen.getAllByText(word).length).toBeGreaterThan(0)
    }
    expect(screen.getByText('Filled (marked invalid)')).toBeInTheDocument()
    const button = screen.getAllByRole('button', { name: /^Details for the/ })[0]!
    expect(button).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(button)
    expect(button).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByText('Compare against the front-month contract.')).toBeInTheDocument()
  })

  it('"Show gap" fetches that week and selects the match', async () => {
    const report = fixtureReconciliation()
    const row = report.rows.find((r) => r.matched)!
    const calls = fakeApi({
      [`GET /gaps?instrument=BTC%40cme-continuous&kind=cme_session&kind=maintenance&hidden=all&formed_from=${encodeURIComponent(row.week_start)}&formed_to=${encodeURIComponent(row.week_end)}`]:
        [200, gapPage([fixtureGap({ id: row.matched!.id })])],
    })
    renderTab()
    const buttons = await screen.findAllByRole('button', { name: /^Show gap of the / })
    await act(async () => {
      await userEvent.click(buttons[0]!)
    })
    await waitFor(() =>
      expect(useUi.getState().selection).toEqual({ kind: 'gap', id: String(row.matched!.id) }),
    )
    expect(calls).toHaveLength(1)
  })
})
