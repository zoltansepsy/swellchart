import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { QueryClient } from '@tanstack/react-query'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { EVENT_INVALIDATES } from '@/features/live/events'
import { queryKeys } from '@/lib/queryKeys'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { SettingsHarness } from '@/test/SettingsHarness'
import {
  recentAlerts,
  telegramBlocked,
  telegramLinked,
  telegramNotLinked,
} from '@/test/settingsFixtures'
import { telegramKeys } from './telegramQueries'

beforeEach(resetStores)
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function renderSection(
  status: unknown,
  { role = 'trader', alerts = [] }: { role?: 'admin' | 'trader'; alerts?: unknown[] } = {},
) {
  let client: QueryClient | undefined
  const view = render(
    <SettingsHarness
      path="/settings/telegram"
      role={role}
      seed={(c) => {
        client = c
        c.setQueryData(telegramKeys.status, status)
        c.setQueryData(telegramKeys.recent, { alerts })
      }}
    />,
  )
  return { ...view, client: () => client! }
}

const code = (seconds: number) => ({
  code: 'Qm9sbGluZ2VyIQ12',
  expires_at: new Date(Date.now() + seconds * 1000).toISOString(),
  deep_link: 'https://t.me/SwellchartBot?start=Qm9sbGluZ2VyIQ12',
  command: '/start Qm9sbGluZ2VyIQ12',
})

describe('Telegram settings', () => {
  it.each([
    ['trader', false],
    ['admin', true],
  ] as const)('says when the bot is not set up (%s)', async (role, hint) => {
    renderSection({ bot_username: null, link: null }, { role })
    expect(await screen.findByText(/not set up yet/)).toBeInTheDocument()
    expect(screen.queryByText(/TELEGRAM_BOT_TOKEN/) !== null).toBe(hint)
    expect(screen.queryByRole('button', { name: 'Link Telegram' })).not.toBeInTheDocument()
  })

  it('shows a code, polls while waiting, then shows the linked chat', async () => {
    let status: unknown = telegramNotLinked
    const calls = fakeApi({
      'POST /telegram/link-code': () => [201, code(900)],
      'GET /telegram': () => [200, status],
      'GET /alerts?limit=20': [200, { alerts: [] }],
    })
    const user = userEvent.setup()
    const { client, unmount } = renderSection(telegramNotLinked)
    await user.click(await screen.findByRole('button', { name: 'Link Telegram' }))
    expect(await screen.findByRole('link', { name: 'Open Telegram' })).toHaveAttribute(
      'href',
      'https://t.me/SwellchartBot?start=Qm9sbGluZ2VyIQ12',
    )
    expect(screen.getByDisplayValue('/start Qm9sbGluZ2VyIQ12')).toBeInTheDocument()
    expect(screen.getByText(/Waiting for Telegram/)).toBeInTheDocument()
    // It polls, and the linked state replaces the code.
    status = telegramLinked
    expect(await screen.findByText(/Linked to @friend/, {}, { timeout: 5000 })).toBeInTheDocument()
    expect(screen.queryByDisplayValue('/start Qm9sbGluZ2VyIQ12')).not.toBeInTheDocument()
    expect(
      calls.filter((c) => c.method === 'GET' && c.path === '/telegram').length,
    ).toBeGreaterThan(0)
    unmount()
    await waitFor(() => expect(client().getMutationCache().getAll()).toHaveLength(0))
    const cached = JSON.stringify(
      client()
        .getQueryCache()
        .getAll()
        .map((q) => q.state.data),
    )
    expect(cached).not.toContain('Qm9sbGluZ2VyIQ12')
  }, 15_000)

  it('offers a new code once the first has expired', async () => {
    fakeApi({ 'POST /telegram/link-code': () => [201, code(-1)] })
    const user = userEvent.setup()
    renderSection(telegramNotLinked)
    await user.click(await screen.findByRole('button', { name: 'Link Telegram' }))
    expect(await screen.findByText('This code expired.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Get a new code' })).toBeInTheDocument()
  })

  it('says why a code could not be made', async () => {
    fakeApi({
      'POST /telegram/link-code': [503, { detail: 'Telegram is not set up on the server yet' }],
    })
    const user = userEvent.setup()
    renderSection(telegramNotLinked)
    await user.click(await screen.findByRole('button', { name: 'Link Telegram' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('not set up on the server')
  })

  it.each([
    [202, { alert_id: 3 }, 'Sent. It arrives within a few seconds.'],
    [429, { detail: 'One test alert a minute' }, 'You can send one test a minute.'],
    [409, { detail: 'Link a Telegram chat first' }, 'Link a chat first.'],
  ] as const)('reports a test alert answered %i', async (status, body, text) => {
    fakeApi({
      'POST /telegram/test': [status, body],
      'GET /alerts?limit=20': [200, { alerts: [] }],
    })
    const user = userEvent.setup()
    renderSection(telegramLinked)
    await user.click(await screen.findByRole('button', { name: 'Send a test alert' }))
    expect(await screen.findByText(text)).toBeInTheDocument()
  })

  it('asks before unlinking', async () => {
    const calls = fakeApi({
      'DELETE /telegram': [204],
      'GET /alerts?limit=20': [200, { alerts: [] }],
    })
    const user = userEvent.setup()
    renderSection(telegramLinked)
    await user.click(await screen.findByRole('button', { name: 'Unlink' }))
    const dialog = await screen.findByRole('alertdialog')
    expect(dialog).toHaveTextContent('Alerts stop until you link a chat again.')
    expect(calls).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: 'Unlink chat' }))
    expect(await screen.findByRole('button', { name: 'Link Telegram' })).toBeInTheDocument()
    expect(calls[0]).toMatchObject({ method: 'DELETE', path: '/telegram' })
  })

  it('warns about a blocked chat and offers to link again', async () => {
    renderSection(telegramBlocked)
    expect(await screen.findByText(/Telegram refused the last alert/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Link again' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Unlink' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Send a test alert' })).not.toBeInTheDocument()
  })

  it('lists recent alerts with their state, and says when there are none', async () => {
    const first = renderSection(telegramLinked, { alerts: recentAlerts })
    const list = await screen.findByRole('region', { name: 'Recent alerts' })
    expect(within(list).getAllByRole('listitem')).toHaveLength(recentAlerts.length)
    expect(within(list).getByText('Paused: a data feed is stale')).toBeInTheDocument()
    expect(within(list).getByText('Not delivered: chat blocked')).toBeInTheDocument()
    expect(within(list).getAllByRole('link', { name: /^Open:/ }).length).toBeGreaterThan(0)
    first.unmount()
    renderSection(telegramLinked)
    expect(await screen.findByText('No alerts yet.')).toBeInTheDocument()
  })

  it('is refreshed by alert events', () => {
    const keys = EVENT_INVALIDATES.alert
    expect(keys).toContainEqual(queryKeys.alerts)
    expect(telegramKeys.status.slice(0, 1)).toEqual([...queryKeys.alerts])
    expect(telegramKeys.recent.slice(0, 1)).toEqual([...queryKeys.alerts])
  })
})
