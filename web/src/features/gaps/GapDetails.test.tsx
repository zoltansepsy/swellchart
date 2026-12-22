import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { chartTargetFor } from '@/features/gaps/showOnChart'
import { GapDetails } from '@/features/gaps/GapDetails'
import { gapKeys } from '@/features/gaps/api'
import { fakeApi } from '@/test/fakeApi'
import { instruments, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureGap, gapPage } from '@/test/gapFixtures'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function Where() {
  return <span data-testid="where">{useLocation().pathname}</span>
}

function renderDetails(
  id: string,
  gaps = [fixtureGap({ id: 1 })],
  seed?: (c: QueryClient) => void,
) {
  return render(
    <Providers
      seed={(c) => {
        c.setQueryData(gapKeys.list({ limit: 5 }), gapPage(gaps))
        seed?.(c)
      }}
    >
      <Routes>
        <Route
          path="*"
          element={
            <>
              <GapDetails id={id} />
              <Where />
            </>
          }
        />
      </Routes>
    </Providers>,
  )
}

describe('GapDetails', () => {
  it('shows a BTC CME gap with its approximate spot level', async () => {
    renderDetails('1')
    expect(
      await screen.findByRole('heading', { level: 3, name: /^BTC session gap up of / }),
    ).toBeInTheDocument()
    expect(screen.getByText('Fill target (CME level)')).toBeInTheDocument()
    expect(screen.getByText(/≈ 95,980 \(approximate\)/)).toBeInTheDocument()
    expect(screen.getByText(/basis \+170 at/)).toBeInTheDocument()
    expect(screen.getByRole('meter', { name: 'Filled' })).toHaveAttribute('aria-valuenow', '0')
    expect(screen.getByRole('link', { name: 'Fill statistics' })).toHaveAttribute(
      'href',
      '/gaps?tab=stats&market=BTC%40cme-continuous&type=session',
    )
  })

  it('shows a partial fill', async () => {
    renderDetails('1', [fixtureGap({ id: 1, status: 'partial', fill_pct: 0.62 })])
    expect(await screen.findByRole('meter', { name: 'Filled' })).toHaveAttribute(
      'aria-valuenow',
      '62',
    )
    expect(screen.getByText('Partial')).toBeInTheDocument()
  })

  it('shows when a gap filled and how long it took', async () => {
    renderDetails('1', [
      fixtureGap({
        id: 1,
        status: 'filled',
        fill_pct: 1,
        filled_at: '2026-12-18T10:00:00Z',
        time_to_fill_seconds: 3 * 86_400,
      }),
    ])
    expect(await screen.findByText('Filled at')).toBeInTheDocument()
    expect(screen.getByText('3 d')).toBeInTheDocument()
  })

  it('shows an FVG without a spot equivalent', async () => {
    renderDetails('1', [
      fixtureGap({
        id: 1,
        kind: 'fvg',
        tier: 'minor',
        tf: '1h',
        spot_equivalent: null,
        instrument: 'BTCUSDT@binance-spot',
      }),
    ])
    expect(await screen.findByText('Fill target')).toBeInTheDocument()
    expect(screen.queryByText('Spot equivalent')).toBeNull()
    expect(screen.getByText(/1h fair value gap/)).toBeInTheDocument()
  })

  it('says untracked gaps are not tracked yet', async () => {
    renderDetails('1', [fixtureGap({ id: 1, tracked: false })])
    expect(
      await screen.findByText('Fill state is not tracked yet for this gap.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('meter')).toBeNull()
  })

  it('says when a gap is no longer in the ledger', async () => {
    fakeApi({
      [`GET /gaps?tier=primary&hidden=all&limit=500`]: [200, gapPage([fixtureGap({ id: 2 })])],
    })
    renderDetails('404')
    expect(
      await screen.findByRole('heading', { name: 'This gap is no longer in the ledger' }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Clear selection' }))
    expect(useUi.getState().selection).toBeNull()
  })

  it('offers a retry after an error', async () => {
    let fail = true
    fakeApi({
      'GET /gaps?tier=primary&hidden=all&limit=500': () =>
        fail ? [500, { detail: 'boom' }] : [200, gapPage([fixtureGap({ id: 404 })])],
    })
    renderDetails('404')
    const retry = await screen.findByRole('button', { name: 'Try again' })
    fail = false
    await userEvent.click(retry)
    await waitFor(() => expect(screen.getByRole('heading', { level: 3 })).toBeInTheDocument())
  })

  it('Show on chart opens the chart, selects the gap last and keeps the BTC spot chart', async () => {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '1d' })
    renderDetails('1')
    await userEvent.click(await screen.findByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState().instrument).toBe('BTCUSDT@binance-spot')
    expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '1' })
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/chart'))
  })

  it('Show on chart switches instrument for an ES gap and closes the phone sheet', async () => {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot', layoutMode: 'phone' })
    renderDetails('1', [
      fixtureGap({ id: 1, instrument: 'ES@cme-continuous', spot_equivalent: null }),
    ])
    await userEvent.click(await screen.findByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState().instrument).toBe('ES@cme-continuous')
    expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '1' })
    expect(useUi.getState().detailSheetOpen).toBe(false)
  })
})

describe('chartTargetFor', () => {
  const btcSpot = instruments[0]!
  it('keeps a BTC chart for BTC CME gaps and switches otherwise', () => {
    expect(chartTargetFor(fixtureGap(), btcSpot, instruments)).toEqual({
      instrument: btcSpot.key,
      timeframe: null,
    })
    expect(
      chartTargetFor(fixtureGap({ instrument: 'ES@cme-continuous' }), btcSpot, instruments),
    ).toEqual({
      instrument: 'ES@cme-continuous',
      timeframe: null,
    })
    expect(chartTargetFor(fixtureGap(), undefined, instruments).instrument).toBe(
      'BTC@cme-continuous',
    )
  })

  it('takes the FVG instrument and timeframe', () => {
    const fvg = fixtureGap({
      kind: 'fvg',
      tier: 'minor',
      tf: '4h',
      instrument: 'BTCUSDT@bybit-perp',
    })
    expect(chartTargetFor(fvg, btcSpot, instruments)).toEqual({
      instrument: 'BTCUSDT@bybit-perp',
      timeframe: '4h',
    })
  })
})
