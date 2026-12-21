import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { NotificationTray } from '@/features/live/NotificationTray'
import { events, resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useLive } from '@/stores/live'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)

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
    expect(items[0]).toHaveTextContent('Feed stale')
    expect(items[0]).toHaveTextContent('BTC · CME continuous')
    expect(items[3]).toHaveTextContent('1d: the leading count is now an impulse up in wave (3)')
    expect(useLive.getState().unread).toBe(0)
  })

  it('selects the item an event is about', async () => {
    useLive.getState().receive(events[0]!)
    tray()
    await userEvent.click(await screen.findByRole('button', { name: /^Notifications/ }))
    await userEvent.click(screen.getByRole('button', { name: /Wave count update/ }))
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id: 'scn-1' })
  })

  it('shows an empty state', async () => {
    tray()
    await userEvent.click(await screen.findByRole('button', { name: 'Notifications' }))
    expect(screen.getByRole('heading', { name: 'Nothing new' })).toBeInTheDocument()
  })
})
