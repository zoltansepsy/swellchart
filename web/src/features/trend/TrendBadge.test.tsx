import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { ChartTrendBadge, TrendBadge } from '@/features/trend/TrendBadge'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'
import type { TrendFilter } from '@/lib/trendFilter'
import { fakeApi } from '@/test/fakeApi'
import { instruments } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedTrend, trendStates } from '@/test/trendFixtures'

afterEach(() => vi.unstubAllGlobals())

function show(data: TrendFilter) {
  render(
    <Providers seed={(c) => seedTrend(c, data)}>
      <TrendBadge />
    </Providers>,
  )
}

const badge = () => screen.getByRole('button', { name: /Trend filter/ })

describe('TrendBadge', () => {
  it('opens its explanation by click, with the numbers of the answer', async () => {
    show(trendStates.up)
    await userEvent.click(badge())
    expect(screen.getByText('Trend filter: risk control for longs')).toBeVisible()
    expect(screen.getByText(/closes 20, 40, 80 and 160 days earlier/)).toBeVisible()
    expect(screen.getByText('Above earlier closes: 4 of 4')).toBeVisible()
    expect(screen.getByText('Volatility: 48% a year')).toBeVisible()
    expect(screen.getByText('Size limit: 62%')).toBeVisible()
    expect(screen.getByText('From the daily close of 25 Dec 00:00 UTC')).toBeVisible()
  })

  it('opens by keyboard', async () => {
    show(trendStates.flat)
    expect(badge()).toHaveTextContent('flat · stand aside on the long side')
    await userEvent.tab()
    await userEvent.keyboard('{Enter}')
    expect(screen.getByText('Size limit: 0%')).toBeVisible()
  })

  it('says from when an out-of-date state is', async () => {
    show(trendStates.stale)
    expect(badge()).toHaveTextContent('size limit 62% · as of 25 Dec')
    await userEvent.click(badge())
    expect(screen.getByText('The newest daily candle has not arrived yet.')).toBeVisible()
  })

  it('says from when the state is after a failed refresh', async () => {
    fakeApi({ 'GET /trend-filter': [500, { detail: 'down' }] })
    render(
      <Providers
        seed={(c) =>
          c.setQueryData([...queryKeys.trendFilter, 'state'], trendStates.up, { updatedAt: 0 })
        }
      >
        <TrendBadge />
      </Providers>,
    )
    await vi.waitFor(() => expect(badge()).toHaveTextContent('size limit 62% · as of 25 Dec'))
    await userEvent.click(badge())
    expect(screen.queryByText(/newest daily candle has not arrived/)).not.toBeInTheDocument()
  })

  it('says what it needs before there is enough history', async () => {
    show(trendStates.notReady)
    expect(badge()).toHaveTextContent('Trend filter: not ready')
    await userEvent.click(badge())
    expect(screen.getByText('It needs 161 daily candles.')).toBeVisible()
  })

  it('shows nothing when the API answers with an error', async () => {
    const calls = fakeApi({ 'GET /trend-filter': [404, { detail: 'Not Found' }] })
    render(
      <Providers>
        <TrendBadge />
      </Providers>,
    )
    await vi.waitFor(() => expect(calls).toHaveLength(1))
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})

describe('ChartTrendBadge', () => {
  const chart = (instrument: Instrument) =>
    render(
      <Providers seed={(c) => seedTrend(c)}>
        <ChartTrendBadge instrument={instrument} />
      </Providers>,
    )

  it('shows on a Bitcoin chart', () => {
    chart(instruments[0]!)
    expect(badge()).toBeInTheDocument()
  })

  it.each(['ETHUSDT', 'ES'])('shows nothing on a %s chart', (symbol) => {
    chart({ ...instruments[0]!, symbol })
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
