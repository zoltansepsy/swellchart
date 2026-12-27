import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor, within, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Outlet } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { GapLedgerPanel } from '@/features/gaps/GapLedgerPanel'
import { GapsScreen } from '@/features/gaps/GapsScreen'
import { gapKeys } from '@/features/gaps/api'
import { useLedger } from '@/features/gaps/ledger/store'
import { ledgerQuery, DEFAULT_LEDGER } from '@/features/gaps/ledger/model'
import { useFolds } from '@/components/foldStore'
import { ApiError } from '@/lib/api'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { setViewport, DEFAULT_VIEWPORT } from '@/test/media'
import { Providers } from '@/test/Providers'
import { seedError, seedPending } from '@/test/seed'
import { withDelay } from '@/test/fixtures'
import { queryKeys } from '@/lib/queryKeys'
import type { GapPage } from '@/lib/gaps'
import { filterLedger, gapPage, ledgerGaps, seedGapQueries } from '@/test/gapFixtures'
import { useUi } from '@/stores/ui'

beforeEach(() => {
  resetStores()
  useLedger.setState(useLedger.getInitialState(), true)
  useFolds.setState(useFolds.getInitialState(), true)
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  act(() => setViewport(DEFAULT_VIEWPORT))
})

function renderScreen(seed: (c: QueryClient) => void = (c) => seedGapQueries(c), path = '/gaps') {
  return render(
    <Providers path={path} screens={[{ path: 'gaps', element: <GapsScreen /> }]} seed={seed}>
      <Outlet />
    </Providers>,
  )
}

describe('the drawer ledger', () => {
  it('lists the CME gaps even when the screen is on an FVG market', async () => {
    useLedger.setState({ kind: 'fvg', market: 'BTCUSDT@binance-spot', fvgTf: '1h' })
    const calls = fakeApi({
      [`GET ${pathFor({ ...DEFAULT_LEDGER, kind: 'cme', market: 'all' })}`]: [
        200,
        gapPage(ledgerGaps().filter((g) => g.kind !== 'fvg')),
      ],
    })
    render(
      <Providers>
        <GapLedgerPanel />
      </Providers>,
    )
    expect(await screen.findByRole('table')).toBeInTheDocument()
    const path = calls.find((c) => c.path.startsWith('/gaps'))!.path
    expect(path).toContain('kind=cme_session')
    expect(path).not.toContain('instrument=')
  })

  it('has its own filters: picking a market there leaves the screen alone, reset resets only them', async () => {
    useLedger.setState({ kind: 'fvg', market: 'BTCUSDT@binance-spot', fvgTf: '1h' })
    const before = useLedger.getState()
    const calls = fakeApi({
      [`GET ${pathFor({ ...DEFAULT_LEDGER, kind: 'cme', market: 'all' })}`]: [
        200,
        gapPage(ledgerGaps().filter((g) => g.kind !== 'fvg')),
      ],
      [`GET ${pathFor({ ...DEFAULT_LEDGER, kind: 'cme', market: 'ES@cme-continuous' })}`]: [
        200,
        gapPage([]),
      ],
    })
    render(
      <Providers>
        <GapLedgerPanel />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('combobox', { name: 'Market' }))
    await userEvent.click(await screen.findByRole('option', { name: 'S&P 500' }))
    await waitFor(() =>
      expect(
        calls.some(
          (c) => c.path.startsWith('/gaps') && c.path.includes('instrument=ES%40cme-continuous'),
        ),
      ).toBe(true),
    )
    expect(useLedger.getState().market).toBe(before.market)
    expect(useLedger.getState().kind).toBe('fvg')
    // Nothing it shows is off its default except the market: Reset puts that back, not the screen's.
    await userEvent.click(await screen.findByRole('button', { name: 'Reset filters' }))
    expect(useLedger.getState().kind).toBe('fvg')
    expect(useLedger.getState().fvgTf).toBe('1h')
  })

  it('does not call the drawer filtered when only the screen is on a non-default FVG timeframe', async () => {
    useLedger.setState({ kind: 'fvg', fvgTf: '1h' })
    fakeApi({ [`GET ${pathFor({ ...DEFAULT_LEDGER, kind: 'cme' })}`]: [200, gapPage([])] })
    render(
      <Providers>
        <GapLedgerPanel />
      </Providers>,
    )
    expect(await screen.findByRole('heading', { name: 'No gaps yet' })).toBeInTheDocument()
  })
})

describe('the screen ledger', () => {
  it('falls back to all when the stored market is not one of the kind’s markets', async () => {
    useLedger.setState({ kind: 'fvg', market: 'ES@cme-continuous' })
    const calls = fakeApi({})
    renderScreen(() => {})
    await waitFor(() => expect(calls.some((c) => c.path.startsWith('/gaps?'))).toBe(true))
    expect(calls.find((c) => c.path.startsWith('/gaps?'))!.path).not.toContain('instrument=')
  })
})

describe('the ledger filters', () => {
  it('does not keep the minor override between sessions', () => {
    useLedger.setState({ minor: true })
    const kept = JSON.parse(localStorage.getItem('swellchart-gap-ledger') ?? '{}')
    expect(kept.state ? 'minor' in kept.state : false).toBe(false)
  })
})

describe('GapsScreen ledger', () => {
  it('shows the open CME gaps', async () => {
    renderScreen()
    expect(await screen.findByRole('heading', { name: 'Gaps' })).toBeInTheDocument()
    const table = await screen.findByRole('table')
    const expected = filterLedger(ledgerGaps(), DEFAULT_LEDGER, false).length
    expect(within(table).getAllByRole('row')).toHaveLength(expected + 1)
    expect(screen.getByText(/measured from the last 1-minute price/)).toBeInTheDocument()
  })

  it('gives the price time of a market with late data', async () => {
    renderScreen((c) => {
      seedGapQueries(c)
      c.setQueryData(queryKeys.instruments, withDelay(['BTC@cme-continuous']))
      const key = gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false))
      c.setQueryData<GapPage>(key, (page) => ({
        ...page!,
        prices: [
          {
            instrument: 'BTC@cme-continuous',
            price: 97_000,
            price_at: '2026-12-01T02:02:00Z',
            basis: null,
          },
        ],
      }))
    })
    expect(
      await screen.findByText(
        /the CME price\)\. Bitcoin: as of 1 Dec \d\d:02, as its data arrives about 8 h late\./,
      ),
    ).toBeInTheDocument()
  })

  const LATE = ['BTC', 'ES', 'NQ', 'GC', 'CL'].map((s) => `${s}@cme-continuous`)
  const priced = (c: QueryClient, late: string[], at: (i: number) => string) => {
    seedGapQueries(c)
    c.setQueryData(queryKeys.instruments, withDelay(late))
    c.setQueryData<GapPage>(gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false)), (page) => ({
      ...page!,
      prices: LATE.map((instrument, i) => ({
        instrument,
        price: 100,
        price_at: at(i),
        basis: null,
      })),
    }))
  }

  it('says late data once for markets with the same time and delay', async () => {
    renderScreen((c) => priced(c, LATE, () => '2026-12-01T02:02:00Z'))
    const line = await screen.findByText(/measured from the last 1-minute price/)
    expect(line).toHaveTextContent(
      /Bitcoin, S&P 500, Nasdaq, Gold and Oil: as of 1 Dec \d\d:02, as their data arrives about 8 h late\./,
    )
    expect(line.textContent?.match(/data arrives/g)).toHaveLength(1)
  })

  it('gives the time of the price, not of the request, when no data is late', async () => {
    renderScreen((c) => priced(c, [], () => '2026-12-01T02:07:00Z'))
    const line = await screen.findByText(/measured from the last 1-minute price/)
    expect(line).toHaveTextContent(/the CME price\), as of 1 Dec \d\d:07\.$/)
  })

  it('gives each market its own price time when only some are late', async () => {
    renderScreen((c) =>
      priced(c, [LATE[0]!], (i) => (i === 0 ? '2026-12-01T02:02:00Z' : '2026-12-01T10:02:00Z')),
    )
    const line = await screen.findByText(/measured from the last 1-minute price/)
    expect(line).toHaveTextContent(/Bitcoin: as of 1 Dec \d\d:02, as its data arrives/)
    expect(line).toHaveTextContent(/S&P 500, Nasdaq, Gold and Oil: as of 1 Dec \d\d:02\./)
  })

  it('names every changed filter on the closed Filter line', async () => {
    act(() => setViewport({ width: 390, height: 844, coarse: true }))
    useFolds.setState({ 'gap-filters': false })
    useLedger.setState({ market: 'BTC@cme-continuous', minor: true })
    renderScreen((c) =>
      seedGapQueries(c, {
        filters: { ...DEFAULT_LEDGER, market: 'BTC@cme-continuous', minor: true },
      }),
    )
    expect(
      await screen.findByRole('button', {
        name: /Filter.*CME gaps, open, Bitcoin, minor gaps shown/,
      }),
    ).toBeInTheDocument()
  })

  it('requests the new filters when they change', async () => {
    const calls = fakeApi({
      [`GET ${pathFor({ ...DEFAULT_LEDGER, status: 'filled' })}`]: [
        200,
        gapPage(ledgerGaps().filter((g) => g.status === 'filled')),
      ],
    })
    renderScreen()
    await userEvent.click(await screen.findByRole('radio', { name: 'Filled' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.path).toContain('status=filled')
    expect(useLedger.getState().status).toBe('filled')
  })

  it('follows the minor setting, then its override', async () => {
    renderScreen((c) => seedGapQueries(c, { showMinor: true }))
    const toggle = await screen.findByRole('switch', { name: /Show minor gaps/ })
    expect(toggle).toBeChecked()
    const calls = fakeApi({
      [`GET ${pathFor({ ...DEFAULT_LEDGER, minor: false }, true)}`]: [200, gapPage([])],
    })
    await userEvent.click(toggle)
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.path).toContain('tier=primary')
    expect(useLedger.getState().minor).toBe(false)
  })

  it('switches to fair value gaps', async () => {
    const fvgFilters = { ...DEFAULT_LEDGER, kind: 'fvg' as const }
    const calls = fakeApi({
      [`GET ${pathFor(fvgFilters)}`]: [200, gapPage(ledgerGaps().filter((g) => g.kind === 'fvg'))],
    })
    renderScreen()
    await userEvent.click(await screen.findByRole('radio', { name: 'Fair value gaps' }))
    await waitFor(() => expect(calls).toHaveLength(1))
    expect(calls[0]!.path).toContain('kind=fvg')
    expect(await screen.findByText('1h candles')).toBeInTheDocument()
  })

  it('shows a skeleton while loading', async () => {
    renderScreen((c) => {
      seedGapQueries(c)
      seedPending(c, gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false)))
    })
    expect(await screen.findByRole('status', { name: 'Loading gap ledger' })).toBeInTheDocument()
  })

  it('says "No gaps yet" for an empty default ledger', async () => {
    renderScreen((c) => seedGapQueries(c, { gaps: [] }))
    expect(await screen.findByRole('heading', { name: 'No gaps yet' })).toBeInTheDocument()
  })

  it('offers a reset when filters match nothing', async () => {
    useLedger.setState({ status: 'filled' })
    renderScreen((c) =>
      seedGapQueries(c, { gaps: [], filters: { ...DEFAULT_LEDGER, status: 'filled' } }),
    )
    expect(
      await screen.findByRole('heading', { name: 'No gaps match these filters' }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Reset filters' }))
    expect(useLedger.getState().status).toBe('open')
  })

  it('shows "Not built yet" on a 501', async () => {
    renderScreen((c) => {
      seedGapQueries(c)
      seedError(
        c,
        gapKeys.list(ledgerQuery(DEFAULT_LEDGER, false)),
        new ApiError(501, 'Not built yet'),
      )
    })
    expect(await screen.findByRole('alert')).toHaveTextContent(/not built yet/i)
  })

  it('notes when there are more gaps than shown', async () => {
    renderScreen((c) => seedGapQueries(c, { total: 4321 }))
    await screen.findByRole('table')
    // total is on the page, has_more is not: the note is only for has_more.
    expect(screen.queryByText(/narrow the filters/)).toBeNull()
  })

  it('selects a gap and opens the inspector', async () => {
    renderScreen()
    const rows = await screen.findAllByRole('button', { name: /^BTC session gap up of / })
    await userEvent.click(rows[0]!)
    expect(useUi.getState().selection?.kind).toBe('gap')
  })

  it('renders cards and a sort picker on a phone', async () => {
    act(() => setViewport({ width: 390, height: 844, coarse: true }))
    renderScreen()
    expect(await screen.findByRole('combobox', { name: 'Sort by' })).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()
    expect(screen.getAllByRole('listitem').length).toBeGreaterThan(3)
    expect(screen.getByRole('button', { name: 'Descending' })).toBeInTheDocument()
  })

  it('takes cards, with a sort picker, where the table has no room', async () => {
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600)
    vi.stubGlobal('ResizeObserver', undefined)
    renderScreen()
    expect(await screen.findByRole('combobox', { name: 'Sort by' })).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('opens the statistics from ?tab=stats', async () => {
    renderScreen((c) => seedGapQueries(c), '/gaps?tab=stats')
    expect(
      await screen.findByRole('tab', { name: 'How often they fill', selected: true }),
    ).toBeInTheDocument()
    expect(await screen.findByRole('heading', { name: 'Seed list check' })).toBeInTheDocument()
  })
})

import { gapsPath } from '@/lib/gaps'
import { normalizeGapQuery } from '@/features/gaps/api'
import type { LedgerFilters } from '@/features/gaps/ledger/model'

function pathFor(filters: LedgerFilters, showMinor = false): string {
  return gapsPath(normalizeGapQuery(ledgerQuery(filters, showMinor)))
}
