import { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useGapNotice } from '@/features/gaps/notice'
import { chartTargetFor } from '@/features/gaps/showOnChart'
import { GapDetails } from '@/features/gaps/GapDetails'
import { gapKeys } from '@/features/gaps/api'
import { queryKeys } from '@/lib/queryKeys'
import { fakeApi } from '@/test/fakeApi'
import { instruments, resetStores, withDelay } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { fixtureGap, gapPage } from '@/test/gapFixtures'
import { useCopilot } from '@/stores/copilot'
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
      await screen.findByRole('heading', { level: 3, name: /^Bitcoin gap, / }),
    ).toBeInTheDocument()
    expect(screen.getByText('Fills at, CME')).toBeInTheDocument()
    expect(screen.getByText('Fills at, spot')).toBeInTheDocument()
    expect(screen.getByText(/≈ 95,980 \(approximate\)/)).toBeInTheDocument()
    expect(screen.getByText(/CME price minus spot price \(BTCUSDT\): \+170 at/)).toBeInTheDocument()
    expect(screen.getByRole('meter', { name: 'Filled so far' })).toHaveAttribute(
      'aria-valuenow',
      '0',
    )
    expect(screen.getByRole('link', { name: 'How often they fill' })).toHaveAttribute(
      'href',
      '/gaps?tab=stats&market=BTC%40cme-continuous&type=session',
    )
  })

  it('gives "Furthest away" as a distance with its unit, not as a price', async () => {
    renderDetails('1', [fixtureGap({ id: 1, max_excursion: 2_400 })])
    expect(await screen.findByText(/2,400 USD/)).toHaveTextContent(
      'how far price moved away from the gap so far',
    )
    expect(screen.queryByText(/price furthest from the gap/)).toBeNull()
  })

  it('counts the distance of an index in points, and until the fill', async () => {
    renderDetails('1', [
      fixtureGap({
        id: 1,
        instrument: 'ES@cme-continuous',
        spot_equivalent: null,
        status: 'filled',
        max_excursion: 40,
      }),
    ])
    expect(await screen.findByText(/40(\.00)? points/)).toHaveTextContent('before it filled')
  })

  it('says "at the price" at the level, not "below"', async () => {
    renderDetails('1', [fixtureGap({ id: 1, distance_pct: 0 })])
    expect(await screen.findByText('at the CME price')).toBeInTheDocument()
    expect(screen.queryByText(/0\.00% (above|below)/)).toBeNull()
  })

  it('calls no fair value gap a minor gap', async () => {
    renderDetails('1', [fixtureGap({ id: 1, kind: 'fvg', tier: 'minor', tf: '1h' })])
    await screen.findByRole('heading', { level: 3 })
    expect(screen.queryByText(/Minor gap/)).toBeNull()
  })

  it('says how late a delayed market is', async () => {
    renderDetails('1', undefined, (c) =>
      c.setQueryData(queryKeys.instruments, withDelay(['BTC@cme-continuous'])),
    )
    expect(
      await screen.findByText(
        /CME data arrives about 8 h late: “Filled so far” and “Away from price” are as of /,
      ),
    ).toBeInTheDocument()
  })

  it('says nothing about a market with fresh data', async () => {
    renderDetails('1')
    await screen.findByRole('heading', { level: 3 })
    expect(screen.queryByText(/late/)).toBeNull()
  })

  it('"Explain" opens the copilot on the gap', async () => {
    renderDetails('1')
    await userEvent.click(await screen.findByRole('button', { name: 'Explain' }))
    expect(useUi.getState().copilotOpen).toBe(true)
    const chat = useCopilot.getState()
    expect(chat.drafts[chat.active]!.topic).toEqual({
      kind: 'gap',
      id: '1',
      title: expect.stringMatching(/^BTC session gap up of /),
    })
  })

  it('shows a partial fill', async () => {
    renderDetails('1', [fixtureGap({ id: 1, status: 'partial', fill_pct: 0.62 })])
    expect(await screen.findByRole('meter', { name: 'Filled so far' })).toHaveAttribute(
      'aria-valuenow',
      '62',
    )
    expect(screen.getByText('Partly filled')).toBeInTheDocument()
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
    expect(await screen.findByText('Filled on')).toBeInTheDocument()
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
    expect(await screen.findByText('Fills at')).toBeInTheDocument()
    expect(screen.queryByText('Fills at, spot')).toBeNull()
    expect(screen.getByRole('heading', { name: /^Bitcoin fair value gap, / })).toBeInTheDocument()
  })

  it('says untracked gaps are not tracked yet', async () => {
    renderDetails('1', [fixtureGap({ id: 1, tracked: false })])
    expect(
      await screen.findByText('Fill state is not tracked yet for this gap.'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('meter')).toBeNull()
  })

  it('disables Show on chart for a gap the chart cannot draw, and says why', async () => {
    renderDetails('1', [fixtureGap({ id: 1, tracked: false })])
    const button = await screen.findByRole('button', { name: 'Show on chart' })
    expect(button).toBeDisabled()
    expect(button).toHaveAccessibleDescription('Fill state is not tracked yet for this gap.')
    expect(button).toHaveAttribute('title', expect.stringContaining('not tracked yet'))
  })

  it('says when a gap is no longer in the ledger', async () => {
    fakeApi({
      'GET /gaps?id=404&hidden=all&source=all': [200, gapPage([fixtureGap({ id: 2 })])],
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
      'GET /gaps?id=404&hidden=all&source=all': () =>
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

describe('Show on chart turns on the layer and handles old gaps', () => {
  it('turns on G for a CME gap and F for an FVG', async () => {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '4h', showGaps: false })
    renderDetails('1')
    await userEvent.click(await screen.findByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState().showGaps).toBe(true)
  })

  it('turns on F for an FVG', async () => {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot', showFvgs: false })
    renderDetails('1', [
      fixtureGap({
        id: 1,
        kind: 'fvg',
        tier: 'minor',
        tf: '1h',
        instrument: 'BTCUSDT@binance-spot',
      }),
    ])
    await userEvent.click(await screen.findByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState().showFvgs).toBe(true)
    expect(useUi.getState().timeframe).toBe('1h')
  })

  it('switches an old gap to 1d and says so', async () => {
    useUi.setState({ instrument: 'BTCUSDT@binance-spot', timeframe: '15m' })
    renderDetails('1', [fixtureGap({ id: 1, formed_at: '2018-12-17T23:00:00Z' })])
    await userEvent.click(await screen.findByRole('button', { name: 'Show on chart' }))
    expect(useUi.getState().timeframe).toBe('1d')
    expect(useGapNotice.getState().text).toBe(
      'Showing 1d: this gap formed before the 15m history reaches.',
    )
  })
})

describe('chartTargetFor', () => {
  const btcSpot = instruments[0]!
  it('keeps a BTC chart for BTC CME gaps and switches otherwise', () => {
    expect(chartTargetFor(fixtureGap(), btcSpot, instruments)).toEqual({
      instrument: btcSpot.key,
      timeframe: null,
      note: null,
    })
    expect(
      chartTargetFor(fixtureGap({ instrument: 'ES@cme-continuous' }), btcSpot, instruments),
    ).toEqual({
      instrument: 'ES@cme-continuous',
      timeframe: null,
      note: null,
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
      note: null,
    })
  })

  it('goes to the CME chart when the spot level is not known', () => {
    const gap = fixtureGap({ spot_equivalent: null })
    expect(chartTargetFor(gap, btcSpot, instruments).instrument).toBe('BTC@cme-continuous')
  })

  it('moves a gap beyond the loaded history to 1d, or 1w when 1d cannot reach it', () => {
    const now = Date.parse('2026-12-22T00:00:00Z') / 1000
    const at = (formed_at: string) => fixtureGap({ formed_at })
    const opts = { timeframe: '15m' as const, now }
    // 50,000 × 15m is about 520 days.
    expect(
      chartTargetFor(at('2026-01-05T00:00:00Z'), btcSpot, instruments, opts).timeframe,
    ).toBeNull()
    const old = chartTargetFor(at('2018-12-17T23:00:00Z'), btcSpot, instruments, opts)
    expect(old.timeframe).toBe('1d')
    expect(old.note).toBe('Showing 1d: this gap formed before the 15m history reaches.')
    const ancient = chartTargetFor(at('1800-01-01T00:00:00Z'), btcSpot, instruments, opts)
    expect(ancient.timeframe).toBe('1w')
    // Already on 1d and within reach: unchanged.
    expect(
      chartTargetFor(at('2018-12-17T23:00:00Z'), btcSpot, instruments, { ...opts, timeframe: '1d' })
        .timeframe,
    ).toBeNull()
  })
})
