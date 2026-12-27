import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { adminInstruments } from '@/test/settingsFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { SettingsHarness } from '@/test/SettingsHarness'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const row = (name: string) => screen.findByRole('switch', { name: `Watch ${name}` })
const ES = 'ES%40cme-continuous'

describe('watched instruments', () => {
  it('asks before unwatching, then sends the encoded key', async () => {
    const calls = fakeApi({
      [`PUT /admin/instruments/${ES}`]: [200, { ...adminInstruments[5], watched: false }],
      'GET /instruments': [200, []],
      'GET /watchlist': [200, { instruments: [] }],
      'GET /admin/instruments': [200, adminInstruments],
    })
    render(<SettingsHarness path="/settings/watched" role="admin" />)
    await userEvent.click(await row('S&P 500 futures'))
    const dialog = await screen.findByRole('alertdialog', {
      name: 'Stop analysing S&P 500 futures?',
    })
    expect(dialog).toHaveTextContent('Who follows it is kept for when it is watched again.')
    expect(calls.filter((c) => c.method === 'PUT')).toHaveLength(0)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Stop watching' }))
    await waitFor(() =>
      expect(calls.find((c) => c.method === 'PUT')).toEqual({
        method: 'PUT',
        path: `/admin/instruments/${ES}`,
        body: { watched: false },
      }),
    )
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
  })

  it('does not unwatch when the admin keeps watching', async () => {
    const calls = fakeApi({})
    render(<SettingsHarness path="/settings/watched" role="admin" />)
    await userEvent.click(await row('S&P 500 futures'))
    await userEvent.click(await screen.findByRole('button', { name: 'Keep watching' }))
    expect(calls).toHaveLength(0)
    expect(screen.getByRole('switch', { name: 'Watch S&P 500 futures' })).toBeChecked()
  })

  it('lists no contract months', async () => {
    const month = { ...adminInstruments[5]!, key: 'ESH7@cme-future', symbol: 'ESH7' }
    fakeApi({
      'GET /instruments': [200, []],
      'GET /watchlist': [200, { instruments: [] }],
      'GET /admin/instruments': [
        200,
        [...adminInstruments, { ...month, kind: 'future', watched: false }],
      ],
    })
    render(<SettingsHarness path="/settings/watched" role="admin" />)
    await row('S&P 500 futures')
    expect(screen.getAllByRole('switch')).toHaveLength(adminInstruments.length)
  })

  it('watches at once', async () => {
    const calls = fakeApi({
      'PUT /admin/instruments/BTCUSD%40bitstamp-spot': [
        200,
        { ...adminInstruments[2], watched: true },
      ],
      'GET /instruments': [200, []],
      'GET /watchlist': [200, { instruments: [] }],
      'GET /admin/instruments': [200, adminInstruments],
    })
    render(<SettingsHarness path="/settings/watched" role="admin" />)
    await userEvent.click(await row('BTCUSD · Bitstamp spot'))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({ watched: true })
  })

  it('locks an instrument that the analysis settings name', async () => {
    render(<SettingsHarness path="/settings/watched" role="admin" />)
    expect(await row('BTCUSDT · Bybit perp')).toBeDisabled()
    expect(screen.getByText(/The plan instrument in the analysis settings/)).toBeInTheDocument()
    expect(await row('BTCUSDT · Binance spot')).toBeDisabled()
    expect(await row('Gold futures')).toBeEnabled()
  })

  it('shows the 409 message', async () => {
    fakeApi({
      'PUT /admin/instruments/NQ%40cme-continuous': [
        409,
        { detail: 'NQ is named somewhere: change that first' },
      ],
    })
    render(<SettingsHarness path="/settings/watched" role="admin" />)
    await userEvent.click(await row('Nasdaq futures'))
    await userEvent.click(await screen.findByRole('button', { name: 'Stop watching' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('NQ is named somewhere')
  })
})
