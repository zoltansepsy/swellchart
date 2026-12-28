import { queryKeys } from '@/lib/queryKeys'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { QueryClient } from '@tanstack/react-query'

import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { setViewport } from '@/test/media'
import { seedError, seedPending } from '@/test/seed'
import { SettingsHarness } from '@/test/SettingsHarness'
import { settingsKeys } from '@/features/settings/queries'
import { ApiError } from '@/lib/api'
import { connected, seedAccount } from '@/test/accountFixtures'
import { userSettings } from '@/test/settingsFixtures'
import type { UserSettings } from '@/lib/settings'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

describe('on desktop', () => {
  it('shows Account at /settings and the personal sections only to a trader', async () => {
    render(<SettingsHarness path="/settings" />)
    const nav = await screen.findByRole('navigation', { name: 'Settings sections' })
    expect(screen.getByRole('heading', { name: 'Account' })).toBeInTheDocument()
    expect(within(nav).getByText('Your settings')).toBeInTheDocument()
    expect(within(nav).queryByText('Admin')).not.toBeInTheDocument()
    expect(within(nav).queryByRole('link', { name: 'Members' })).not.toBeInTheDocument()
    expect(within(nav).getByRole('link', { name: 'Account' })).toHaveAttribute(
      'aria-current',
      'page',
    )
  })

  it('has the Bybit connection section', async () => {
    render(<SettingsHarness path="/settings" />)
    const nav = await screen.findByRole('navigation', { name: 'Settings sections' })
    expect(within(nav).getByRole('link', { name: 'Bybit connection' })).toHaveAttribute(
      'href',
      '/settings/bybit',
    )
  })

  it('sends a trader away from an admin section and from an unknown one', async () => {
    render(<SettingsHarness path="/settings/members" />)
    expect(await screen.findByRole('heading', { name: 'Account' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Invite member' })).not.toBeInTheDocument()
  })

  it('shows an admin the admin sections', async () => {
    render(<SettingsHarness path="/settings" role="admin" />)
    const nav = await screen.findByRole('navigation', { name: 'Settings sections' })
    for (const name of ['Analysis settings', 'Watched markets', 'Members'])
      expect(within(nav).getByRole('link', { name })).toBeInTheDocument()
    await userEvent.click(within(nav).getByRole('link', { name: 'Members' }))
    expect(await screen.findByRole('button', { name: 'Invite member' })).toBeInTheDocument()
  })

  it('states the two limits on the Account page', async () => {
    render(<SettingsHarness path="/settings/account" />)
    expect(await screen.findByText(/technically see everything/)).toBeInTheDocument()
    expect(screen.getByText(/you would notice/)).toBeInTheDocument()
  })

  it('asks before leaving a page with unsaved changes', async () => {
    render(<SettingsHarness path="/settings/risk" />)
    await userEvent.type(await screen.findByRole('textbox', { name: /^Max leverage/ }), '0')
    await userEvent.click(screen.getByRole('link', { name: 'Fees and slippage' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Leave without saving?' })
    expect(dialog).toHaveTextContent('Your changes to Risk and sizing will be lost.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Keep editing' }))
    expect(screen.getByRole('textbox', { name: /^Max leverage/ })).toHaveValue('50')
    await userEvent.click(screen.getByRole('link', { name: 'Fees and slippage' }))
    await userEvent.click(await screen.findByRole('button', { name: 'Discard changes' }))
    expect(await screen.findByRole('textbox', { name: /^Fee per side/ })).toBeInTheDocument()
  })

  it('shows loading and error states', async () => {
    const { unmount } = render(
      <SettingsHarness path="/settings/risk" seed={(c) => seedPending(c, settingsKeys.mine)} />,
    )
    expect(await screen.findByRole('status', { name: 'Loading settings' })).toBeInTheDocument()
    unmount()
    render(
      <SettingsHarness
        path="/settings/risk"
        seed={(c) => seedError(c, settingsKeys.mine, new ApiError(503, 'Database is down'))}
      />,
    )
    expect(await screen.findByRole('alert')).toHaveTextContent('Database is down')
  })
})

describe('on a phone', () => {
  beforeEach(() => setViewport({ width: 390, height: 844, coarse: true }))

  it('lists the sections at /settings and shows one with a back link', async () => {
    render(<SettingsHarness path="/settings" />)
    expect(await screen.findByRole('heading', { level: 1, name: 'Settings' })).toBeInTheDocument()
    expect(screen.getByText('Signed in as Trader · Trader')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('link', { name: /Risk and sizing/ }))
    expect(
      await screen.findByRole('heading', { level: 1, name: 'Risk and sizing' }),
    ).toBeInTheDocument()
    await userEvent.click(screen.getByRole('link', { name: /Settings/ }))
    expect(await screen.findByRole('link', { name: /Risk and sizing/ })).toBeInTheDocument()
  })

  it('has a row for the Bybit account only while one is connected', async () => {
    const { unmount } = render(<SettingsHarness path="/settings" />)
    expect(await screen.findByRole('link', { name: /Bybit connection/ })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Bybit account/ })).not.toBeInTheDocument()
    unmount()
    render(
      <SettingsHarness path="/settings" seed={(c) => seedAccount(c, { account: connected() })} />,
    )
    expect(await screen.findByRole('link', { name: /Bybit account/ })).toHaveAttribute(
      'href',
      '/account',
    )
  })

  it('works without waiting for the network', async () => {
    fakeApi({})
    render(<SettingsHarness path="/settings/risk" />)
    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: /^Max leverage/ })).toBeVisible(),
    )
  })
})

it('shows the alerts page when the server does not send the account switches yet', async () => {
  const missing = [
    'account_sync_failing',
    'account_margin_mode',
    'position_no_stop',
    'position_no_stop_other_symbols',
    'position_near_liquidation',
    'road_map',
    'trend_filter',
    'release_heads_up',
    'release_heads_up_minutes',
    'news_hack_outage',
    'news_etf',
    'news_regulation',
    'news_macro',
    'news_exchange',
    'news_per_hour',
    'news_tree',
    'price_move',
  ]
  const alerts = Object.fromEntries(
    Object.entries(userSettings.alerts).filter(([key]) => !missing.includes(key)),
  ) as UserSettings['alerts']
  render(
    <SettingsHarness
      path="/settings/alerts"
      seed={(c) => c.setQueryData(settingsKeys.mine, { ...userSettings, alerts })}
    />,
  )
  for (const name of [
    'Before a release',
    'ETFs',
    'Road map events',
    'Size limit changes',
    'Position near liquidation',
    'Position without a stop',
    'Sync failing',
  ])
    expect(await screen.findByRole('switch', { name })).not.toBeChecked()
  expect(screen.queryByRole('alert')).not.toBeInTheDocument()
})

it('tells a member who follows no market at the top of the alert settings', async () => {
  render(
    <SettingsHarness
      path="/settings/alerts"
      seed={(c) => c.setQueryData(queryKeys.watchlist, { instruments: [] })}
    />,
  )
  expect(await screen.findByText(/You follow no market/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Choose markets' })).toHaveAttribute(
    'href',
    '/settings/instruments',
  )
})

it('switches the road map alerts off', async () => {
  const calls = fakeApi({})
  render(<SettingsHarness path="/settings/alerts" />)
  const toggle = await screen.findByRole('switch', { name: 'Road map events' })
  expect(toggle).toBeChecked()
  await userEvent.click(toggle)
  await userEvent.click(screen.getByRole('button', { name: /^Save/ }))
  await waitFor(() => expect(calls.some((c) => c.method !== 'GET')).toBe(true))
  expect(JSON.stringify(calls.find((c) => c.method !== 'GET')?.body)).toContain('"road_map":false')
})

it('switches the trend filter alert off', async () => {
  const calls = fakeApi({})
  render(<SettingsHarness path="/settings/alerts" />)
  const toggle = await screen.findByRole('switch', { name: 'Size limit changes' })
  expect(toggle).toBeChecked()
  await userEvent.click(toggle)
  await userEvent.click(screen.getByRole('button', { name: /^Save/ }))
  await waitFor(() => expect(calls.some((c) => c.method !== 'GET')).toBe(true))
  expect(JSON.stringify(calls.find((c) => c.method !== 'GET')?.body)).toContain(
    '"trend_filter":false',
  )
})

describe('the equity notice and source', () => {
  const risk = (source: 'manual' | 'bybit') => (c: QueryClient) =>
    c.setQueryData(settingsKeys.mine, {
      ...userSettings,
      risk: { ...userSettings.risk, equity_source: source, account_equity_usd: null },
    })

  it.each([
    ['manual', true],
    ['bybit', false],
  ] as const)('asks for an own figure with the %s source: %s', async (source, asks) => {
    render(<SettingsHarness path="/settings/risk" seed={risk(source)} />)
    await screen.findByRole('textbox', { name: /^Account equity/ })
    expect(screen.queryByText(/^Set your account equity/) !== null).toBe(asks)
  })

  it('says what the portfolio warning counts', async () => {
    render(<SettingsHarness path="/settings/risk" />)
    expect(
      await screen.findByText(/armed and taken plans and open positions together/),
    ).toBeInTheDocument()
  })

  it('saves the chosen source', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, userSettings] })
    render(<SettingsHarness path="/settings/risk" />)
    await userEvent.click(await screen.findByRole('radio', { name: 'Bybit account' }))
    expect(screen.getByText('Not used while the source is your Bybit account.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save changes' }))
    await waitFor(() => expect(calls.some((c) => c.method === 'PUT')).toBe(true))
    expect(calls.find((c) => c.method === 'PUT')?.body).toEqual({
      risk: { equity_source: 'bybit' },
    })
  })
})
