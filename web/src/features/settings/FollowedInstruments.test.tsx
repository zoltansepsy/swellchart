import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ApiError } from '@/lib/api'
import { queryKeys } from '@/lib/queryKeys'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { SettingsHarness } from '@/test/SettingsHarness'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const follow = (name: string) => screen.findByRole('switch', { name: `Follow ${name}` })

describe('followed markets', () => {
  it('lists the watched instruments with what is followed', async () => {
    render(<SettingsHarness path="/settings/instruments" />)
    expect(await follow('BTCUSDT · Bybit perp')).toBeChecked()
    expect(await follow('S&P 500 futures')).toBeChecked()
    expect(await follow('BTCUSDT · Binance spot')).not.toBeChecked()
    expect(screen.queryByRole('switch', { name: /Bitstamp/ })).not.toBeInTheDocument()
  })

  it('sends the full next set in the instruments order, and shows it while saving', async () => {
    let finish: () => void = () => {}
    const calls = fakeApi({
      'PUT /watchlist': () =>
        new Promise((resolve) => {
          finish = () =>
            resolve([
              200,
              { instruments: ['BTCUSDT@binance-spot', 'BTCUSDT@bybit-perp', 'ES@cme-continuous'] },
            ])
        }),
    })
    render(<SettingsHarness path="/settings/instruments" />)
    const binance = await follow('BTCUSDT · Binance spot')
    await userEvent.click(binance)
    await waitFor(() => expect(binance).toBeChecked())
    expect(binance).toBeDisabled() // one save at a time
    expect(calls[0]?.body).toEqual({
      instruments: ['BTCUSDT@binance-spot', 'BTCUSDT@bybit-perp', 'ES@cme-continuous'],
    })
    finish()
    await waitFor(() => expect(binance).toBeEnabled())
    expect(binance).toBeChecked()
  })

  it('goes back and shows the message when the API refuses', async () => {
    fakeApi({
      'PUT /watchlist': [
        422,
        { detail: { code: 'not_watched', message: 'Not a watched instrument: GC@cme-continuous' } },
      ],
    })
    render(<SettingsHarness path="/settings/instruments" />)
    const binance = await follow('BTCUSDT · Binance spot')
    await userEvent.click(binance)
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Not a watched instrument: GC@cme-continuous',
    )
    expect(binance).not.toBeChecked()
  })

  it('refreshes the instruments and the follows after a refusal', async () => {
    const calls = fakeApi({
      'PUT /watchlist': [
        422,
        { detail: { code: 'not_watched', message: 'Not a watched instrument: ES@cme-continuous' } },
      ],
      'GET /instruments': [200, []],
      'GET /watchlist': [200, { instruments: [] }],
    })
    render(<SettingsHarness path="/settings/instruments" />)
    await userEvent.click(await follow('BTCUSDT · Binance spot'))
    await waitFor(() =>
      expect(
        calls
          .filter((c) => c.method === 'GET')
          .map((c) => c.path)
          .sort(),
      ).toEqual(['/instruments', '/watchlist']),
    )
  })

  it('says so when nothing is followed', async () => {
    render(
      <SettingsHarness
        path="/settings/instruments"
        seed={(c) => c.setQueryData(queryKeys.watchlist, { instruments: [] })}
      />,
    )
    expect(
      await screen.findByText(
        'You follow no market, so you get no new trade plans, and no Telegram alerts about wave counts, gaps or the trend filter.',
      ),
    ).toBeInTheDocument()
  })

  it('has an empty state when no instrument is watched, with a link for an admin', async () => {
    render(
      <SettingsHarness
        path="/settings/instruments"
        role="admin"
        seed={(c) => c.setQueryData(queryKeys.instruments, [])}
      />,
    )
    expect(
      await screen.findByRole('heading', { name: 'No markets are watched' }),
    ).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Choose watched markets' })).toHaveAttribute(
      'href',
      '/settings/watched',
    )
  })

  it('shows an error when the instruments cannot load', async () => {
    const { seedError } = await import('@/test/seed')
    render(
      <SettingsHarness
        path="/settings/instruments"
        seed={(c) => seedError(c, queryKeys.watchlist, new ApiError(503, 'Database is down'))}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Database is down')
  })
})
