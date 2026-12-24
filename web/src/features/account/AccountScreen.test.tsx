import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { ApiError } from '@/lib/api'
import type { Connection, Position } from '@/lib/account'
import { AccountHarness } from '@/test/AccountHarness'
import {
  ago,
  connected,
  figures,
  fill,
  firstCheck,
  noAddress,
  notConnected,
  notSetUp,
  position,
  type SeedAccount,
} from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { seedError, seedPending } from '@/test/seed'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const show = (seed: SeedAccount = {}, role: 'admin' | 'trader' = 'trader') =>
  render(<AccountHarness role={role} account={() => seed} />)

const heading = (name: string) => screen.queryByRole('heading', { name })
const SECTIONS = ['Equity', 'Fee rates', 'Open positions', 'Recent fills']

describe('without a connected account', () => {
  it('offers to connect one', async () => {
    show({ account: notConnected })
    expect(await screen.findByRole('link', { name: 'Connect in Settings' })).toHaveAttribute(
      'href',
      '/settings/bybit',
    )
    expect(heading('No Bybit account connected')).toBeInTheDocument()
  })

  it.each([
    ['trader', notSetUp],
    ['admin', notSetUp],
    ['trader', noAddress],
  ] as const)('tells a %s the server is not ready', async (role, account) => {
    show({ account }, role)
    expect(await screen.findByRole('heading', { name: 'Not set up yet' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'See what is missing' }) !== null).toBe(
      role === 'admin',
    )
  })
})

describe('with a connected account', () => {
  it('says which plan a fill belongs to, or that it has none', async () => {
    show({
      fills: {
        executions: [
          fill({ exec_id: 'planned', trade_plan_id: 17 }),
          fill({ exec_id: 'none', no_plan: true }),
          fill({ exec_id: 'open' }),
        ],
        next: null,
      },
    })
    expect(await screen.findByRole('link', { name: 'Plan #17' })).toHaveAttribute(
      'href',
      '/plans?plan=17',
    )
    expect(screen.getAllByText('No plan')).toHaveLength(1)
  })

  it('shows every section and the age of the last sync', async () => {
    show()
    expect(await screen.findByText(/Last full sync/)).toHaveTextContent('2 min ago')
    for (const name of SECTIONS) expect(heading(name)).toBeInTheDocument()
    expect(screen.getAllByText('$12,480.52')).toHaveLength(2) // the total and its one coin
    expect(screen.getByText('Maker 0.0200% · Taker 0.0550%')).toBeInTheDocument()
    expect(screen.queryByText(/Old:/)).not.toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('claims no positions before the first full sync', async () => {
    show({ account: firstCheck(), positions: [], fills: { executions: [], next: null } })
    expect(await screen.findByText(/appear here after the first full sync/)).toBeInTheDocument()
    for (const name of SECTIONS) expect(heading(name)).not.toBeInTheDocument()
    expect(screen.queryByText('No open positions.')).not.toBeInTheDocument()
  })

  it('shows what was read before the first full sync', async () => {
    show({ account: firstCheck({ fees: connected().connection!.fees }) })
    expect(await screen.findByText(/Maker 0\.0200%/)).toBeInTheDocument()
    expect(heading('Open positions')).not.toBeInTheDocument()
  })

  it.each<[Partial<Connection>, RegExp]>([
    [{ status: 'failing', reason: 'unavailable' }, /last figures Swellchart read/],
    [{ status: 'blocked', reason: 'ip_mismatch' }, /last figures Swellchart read/],
    [{ status: 'stopped', reason: 'key_rejected' }, /last figures Swellchart read/],
    [{ status: 'checking' }, /figures read with the old one/],
    [{}, /not fully read in the last 15 minutes/],
  ])('keeps old figures and says so: %o', async (changes, text) => {
    show({ account: connected({ ...changes, stale: true }) })
    expect(await screen.findByText(text)).toBeInTheDocument()
    for (const name of SECTIONS) expect(heading(name)).toBeInTheDocument()
    expect(screen.getAllByText(/Old: read/).length).toBeGreaterThan(2)
    expect(screen.queryByRole('link', { name: 'Connect a new key' }) !== null).toBe(
      changes.status === 'stopped',
    )
  })

  it('marks everything old once the last full read is over 15 minutes ago', async () => {
    // The server has not been heard from since it said `stale: false`.
    show({ account: connected({ last_sync_at: ago(2 * 3_600_000) }), positions: [] })
    expect(await screen.findByText('Connected, but not up to date')).toBeInTheDocument()
    expect(screen.getByText(/last fully read 2 h ago/)).toBeInTheDocument()
    expect(screen.getAllByText(/Old: read/).length).toBeGreaterThan(1)
    expect(screen.getByText('No open positions when last read, 2 h ago.')).toBeInTheDocument()
    expect(screen.queryByText('No open positions.')).not.toBeInTheDocument()
  })

  it('grows old on its own tick while the server gives no answer', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      fakeApi({
        'GET /account': [503, { detail: 'Down' }],
        'GET /positions': [503, { detail: 'Down' }],
        'GET /executions?limit=50': [503, { detail: 'Down' }],
      })
      show({ positions: [], fills: { executions: [], next: null } })
      expect(await screen.findByText('No open positions.')).toBeInTheDocument()
      await vi.advanceTimersByTimeAsync(16 * 60_000)
      expect(screen.getByText('The server cannot be reached')).toBeInTheDocument()
      expect(
        screen.getByText(/No open positions when last read, 1[78] min ago/),
      ).toBeInTheDocument()
      expect(screen.getByText(/No fills when last read/)).toBeInTheDocument()
      expect(screen.getAllByText(/Old: read/).length).toBeGreaterThan(1)
    } finally {
      vi.useRealTimers()
    }
  })

  it.each([
    ['cross', /uses cross margin/],
    ['portfolio', /uses portfolio margin/],
  ] as const)('warns about %s margin', async (mode, text) => {
    show({ account: connected({ margin_mode: mode }) })
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it.each<[string, Partial<Position>, RegExp]>([
    ['no stop', { stop: null, exits: [] }, /^No stop on this position\.$/],
    ['a partial stop', { stop_covers_all: false }, /covers only part of the position/],
    [
      'only a trailing stop',
      { stop: null, exits: [], trailing_stop: 500 },
      /has no fixed stop\. Its trailing stop may not be active yet/,
    ],
    [
      'auto-add margin without a stop',
      { stop: null, exits: [], auto_add_margin: true },
      /you can lose more than this position's margin/,
    ],
    ['auto-add margin with a stop', { auto_add_margin: true }, /Bybit adds margin from/],
    ['no liquidation price', { liq_price: null }, /Not given by Bybit/],
    ['hedge mode', { position_idx: 1 }, /Hedge mode/],
  ])('shows a position with %s', async (_, changes, text) => {
    show({ positions: [position(changes)] })
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('marks a liquidation price in cross margin as an estimate', async () => {
    show({ account: connected({ margin_mode: 'cross' }), positions: [position()] })
    expect(await screen.findByText('≈ 91,420.0 estimate')).toBeInTheDocument()
  })

  it('lists stops before take-profits and no stop twice', async () => {
    show({ positions: [position()] })
    const card = await screen.findByRole('article')
    const lines = within(card)
      .getAllByRole('listitem')
      .map((li) => li.textContent)
    expect(lines).toEqual(['Stop 98,000.0 · whole position', 'Take-profit 110,000.0 · 0.05 BTC'])
  })

  it('says when there is nothing', async () => {
    show({ positions: [], fills: { executions: [], next: null } })
    expect(await screen.findByText('No open positions.')).toBeInTheDocument()
    expect(screen.getByText('No fills yet.')).toBeInTheDocument()
  })

  it('reads older fills after the cursor and keeps them when a page fails', async () => {
    const cursor = '2026-12-20T00:00:00Z~e-1'
    const older = '2026-12-19T00:00:00Z~e-0'
    const calls = fakeApi({
      [`GET /executions?limit=50&before=${encodeURIComponent(cursor)}`]: [
        200,
        { executions: [fill({ exec_id: 'e-0', symbol: 'ETHUSDT' })], next: older },
      ],
      [`GET /executions?limit=50&before=${encodeURIComponent(older)}`]: [503, { detail: 'Down' }],
    })
    const user = userEvent.setup()
    show({ fills: { executions: [fill()], next: cursor } })
    await user.click(await screen.findByRole('button', { name: 'Show older fills' }))
    expect(await screen.findByText('ETHUSDT')).toBeInTheDocument()
    expect(calls).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Show older fills' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load older fills.')
    expect(screen.getByText('ETHUSDT')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show older fills' })).toBeEnabled()
  })

  it('has a loading state and an error state with a retry', async () => {
    const { unmount } = render(<AccountHarness seed={(c) => seedPending(c, accountKeys.status)} />)
    expect(
      await screen.findByRole('status', { name: 'Loading your Bybit account' }),
    ).toBeInTheDocument()
    unmount()
    fakeApi({ 'GET /account': [200, notConnected] })
    render(
      <AccountHarness
        seed={(c) => seedError(c, accountKeys.status, new ApiError(503, 'Database is down'))}
      />,
    )
    const alert = await screen.findByRole('alert')
    await userEvent.click(within(alert).getByRole('button'))
    await waitFor(() => expect(heading('No Bybit account connected')).toBeInTheDocument())
  })
})

describe('the fee plans are sized with', () => {
  it.each([
    ['account', 'Plans use your taker rate on both sides.'],
    ['own', 'Plans use your own rate, 0.0500%, from Settings › Fees and slippage.'],
    ['default', 'Plans use the default rate, 0.0550%.'],
  ] as const)('%s', async (source, text) => {
    const fee_per_side = source === 'own' ? 0.0005 : 0.00055
    show({ account: { ...connected(), figures: figures({ fee_source: source, fee_per_side }) } })
    const rates = (await screen.findByRole('heading', { name: 'Fee rates' })).closest('section')!
    expect(rates).toHaveTextContent(text)
  })
})
