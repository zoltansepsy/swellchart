import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { NotificationTray } from '@/features/live/NotificationTray'
import { MatchDialogHost } from '@/features/matches/MatchDialogHost'
import { events, resetStores } from '@/test/fixtures'
import { match, matchList, seedMatches } from '@/test/matchFixtures'
import { firstCheck } from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { queryKeys } from '@/lib/queryKeys'
import { useAccount } from '@/features/account/queries'
import { Providers } from '@/test/Providers'
import { useLive } from '@/stores/live'
import { useMatchReview } from '@/stores/matchReview'
import { useUi } from '@/stores/ui'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const tray = () =>
  render(
    <Providers>
      <NotificationTray />
    </Providers>,
  )

describe('NotificationTray', () => {
  it('shows the unread count in the label', async () => {
    for (const row of events.slice(0, 2)) useLive.getState().receive(row)
    tray()
    expect(
      await screen.findByRole('button', { name: 'Notifications, 2 unread' }),
    ).toBeInTheDocument()
  })

  it('lists events newest first and marks them read when opened', async () => {
    for (const row of events) useLive.getState().receive(row)
    tray()
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    const items = within(screen.getByRole('list', { name: 'Recent events' })).getAllByRole(
      'listitem',
    )
    expect(items).toHaveLength(4)
    expect(items[0]).toHaveTextContent('Prices are not arriving')
    expect(items[0]).toHaveTextContent('BTC · CME continuous')
    expect(items[3]).toHaveTextContent(
      'BTCUSDT · Binance spot, 1 day wave counts: 3 new, 10 re-ranked, 2 dropped',
    )
    expect(useLive.getState().unread).toBe(0)
  })

  it('selects the item an event is about', async () => {
    useLive.getState().receive(events[0]!)
    tray()
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    await userEvent.click(screen.getByRole('button', { name: /Wave count update/ }))
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-1' })
  })

  it('links a finished backtest and closes', async () => {
    useLive.getState().receive({
      id: 9,
      ts: '2026-12-21T14:00:00Z',
      type: 'backtest',
      ref_id: '7',
      user_id: 'user-1',
      payload: { kind: 'succeeded', run_id: 7 },
    })
    tray()
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    const link = screen.getByRole('link', { name: /Backtest #7 finished/ })
    expect(link).toHaveAttribute('href', '/backtests/7')
    await userEvent.click(link)
    expect(screen.queryByRole('list', { name: 'Recent events' })).not.toBeInTheDocument()
  })

  it('shows an empty state that leads to the alert settings', async () => {
    render(
      <Providers
        seed={(c) => c.setQueryData(queryKeys.watchlist, { instruments: ['BTCUSDT@binance-spot'] })}
      >
        <NotificationTray />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Notifications' }))
    expect(await screen.findByRole('heading', { name: 'Nothing new' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Choose alerts' })).toHaveAttribute(
      'href',
      '/settings/alerts',
    )
  })

  it('says it above the events too, which everybody gets', async () => {
    useLive.getState().receive(events[1]!)
    render(
      <Providers seed={(c) => c.setQueryData(queryKeys.watchlist, { instruments: [] })}>
        <NotificationTray />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    expect(await screen.findByRole('heading', { name: 'You follow no market' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Choose markets' })).toHaveAttribute(
      'href',
      '/settings/instruments',
    )
    expect(screen.getByRole('list', { name: 'Recent events' })).toBeInTheDocument()
  })

  it('says nothing of following while the markets are not read', async () => {
    fakeApi({ 'GET /watchlist': [500, { detail: 'no' }] })
    useLive.getState().receive(events[1]!)
    tray()
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    expect(screen.getByRole('list', { name: 'Recent events' })).toBeInTheDocument()
    expect(screen.queryByText(/You follow no market/)).not.toBeInTheDocument()
  })

  it('tells a member who follows no market, and leads to the switches', async () => {
    render(
      <Providers seed={(c) => c.setQueryData(queryKeys.watchlist, { instruments: [] })}>
        <NotificationTray />
      </Providers>,
    )
    await userEvent.click(await screen.findByRole('button', { name: 'Notifications' }))
    expect(await screen.findByRole('heading', { name: 'You follow no market' })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Choose markets' })).toHaveAttribute(
      'href',
      '/settings/instruments',
    )
  })
})

describe('NotificationTray: trades to confirm', () => {
  const five = [101, 102, 103, 104, 105].map((id) => match({ plan_id: id }))
  const withMatches = (matches = [match()]) =>
    render(
      <Providers seed={(c) => seedMatches(c, matches)}>
        <NotificationTray />
      </Providers>,
    )

  it.each<[number, number, string]>([
    [1, 0, 'Notifications, 1 trade to confirm'],
    [2, 1, 'Notifications, 2 trades to confirm, 1 unread'],
  ])('counts %s trades and %s events in the label', async (trades, unread, label) => {
    for (const row of events.slice(0, unread)) useLive.getState().receive(row)
    withMatches(five.slice(0, trades))
    const bell = await screen.findByRole('button', { name: label })
    expect(bell).toHaveTextContent(String(trades + unread))
  })

  it('shows at most three rows and a link to the rest, and opening it clears nothing', async () => {
    withMatches([...five, match({ plan_id: 106, state: 'confirmed' })])
    await userEvent.click(await screen.findByRole('button', { name: /5 trades/ }))
    const group = screen.getByRole('region', { name: 'Trades to confirm' })
    expect(within(group).getAllByRole('button')).toHaveLength(3)
    expect(within(group).getByRole('link', { name: 'All 5 on the Plans screen' })).toHaveAttribute(
      'href',
      '/plans',
    )
    expect(screen.queryByText('Nothing new')).not.toBeInTheDocument()
    expect(
      screen.getByRole('button', { name: 'Notifications, 5 trades to confirm', hidden: true }),
    ).toBeInTheDocument()
  })

  it('opens the dialog from a row and closes', async () => {
    withMatches()
    await userEvent.click(await screen.findByRole('button', { name: /to confirm/ }))
    await userEvent.click(screen.getByRole('button', { name: /Is this your plan #101/ }))
    expect(useMatchReview.getState().match?.plan_id).toBe(101)
    expect(screen.queryByRole('region', { name: 'Trades to confirm' })).not.toBeInTheDocument()
  })

  it('leaves the focus in the dialog, and gets it back from there', async () => {
    render(
      <Providers seed={(c) => seedMatches(c, [match()])}>
        <NotificationTray />
        <MatchDialogHost />
      </Providers>,
    )
    const bell = await screen.findByRole('button', { name: /to confirm/ })
    await userEvent.click(bell)
    await userEvent.click(screen.getByRole('button', { name: /Is this your plan #101/ }))
    const title = await screen.findByRole('heading', { name: 'Is this trade one of your plans?' })
    await waitFor(() => expect(title).toHaveFocus())
    await userEvent.click(screen.getByRole('button', { name: 'Later' }))
    await waitFor(() => expect(bell).toHaveFocus())
  })

  it('says nothing new only when there is neither', async () => {
    withMatches([])
    await userEvent.click(await screen.findByRole('button', { name: 'Notifications' }))
    expect(await screen.findByText('Nothing new')).toBeInTheDocument()
  })
})

describe('NotificationTray: a key of another Bybit user', () => {
  it('forgets the old account’s trades at once', async () => {
    let matches = [match()]
    fakeApi({
      'GET /matches': () => [200, matchList(matches)],
      'GET /account': () => {
        matches = []
        return [200, firstCheck()]
      },
    })
    function Status() {
      const account = useAccount()
      return <button onClick={() => void account.refetch()}>read the account</button>
    }
    render(
      <Providers seed={(c) => seedMatches(c, [match()])}>
        <NotificationTray />
        <Status />
      </Providers>,
    )
    await screen.findByRole('button', { name: 'Notifications, 1 trade to confirm' })
    await userEvent.click(screen.getByRole('button', { name: 'read the account' }))
    expect(await screen.findByRole('button', { name: 'Notifications' })).toBeInTheDocument()
  })
})
