import type { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import type { Account, Connection } from '@/lib/account'
import {
  ago,
  ahead,
  connected,
  firstCheck,
  noAddress,
  notConnected,
  notSetUp,
  seedAccount,
  WORKER_IPS,
} from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { SettingsHarness } from '@/test/SettingsHarness'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const DAY = 86_400_000

function renderSection(account: Account, role: 'admin' | 'trader' = 'trader') {
  let client: QueryClient | undefined
  render(
    <SettingsHarness
      path="/settings/bybit"
      role={role}
      seed={(c) => {
        client = c
        seedAccount(c, { account })
      }}
    />,
  )
  return () => client!
}

const form = () => screen.queryByLabelText('API secret')
const found = (text: RegExp | string) => screen.findByText(text)

describe('before a key is connected', () => {
  it.each([
    ['trader', notSetUp, /An admin has to finish it on the server first/],
    ['admin', notSetUp, /Set BYBIT_KEY_SEAL_PUBLIC_KEY/],
    ['trader', noAddress, /Do not make the key yet/],
    ['admin', noAddress, /The server's address is missing/],
  ] as const)('asks a %s for no key while the server is not ready', async (role, account, text) => {
    renderSection(account, role)
    expect(await found(text)).toBeInTheDocument()
    expect(screen.queryByText(/WORKER_OUTBOUND_IPS/) !== null).toBe(role === 'admin')
    expect(form()).not.toBeInTheDocument()
  })

  it.each([
    [['203.0.113.10'], 'Server address', /enter this address/],
    [['203.0.113.10', '203.0.113.11'], 'Server addresses', /enter all of these addresses/],
  ])('shows the steps with the address %s', async (ips, label, sentence) => {
    renderSection({ ...notConnected, worker_ips: ips })
    expect(await screen.findByLabelText(label)).toHaveValue(ips.join(','))
    expect(screen.getByText(sentence)).toBeInTheDocument()
    expect(form()).toBeInTheDocument()
  })

  it('copies the address, or selects it when it cannot', async () => {
    const user = userEvent.setup()
    renderSection(notConnected)
    await user.click(await screen.findByRole('button', { name: 'Copy' }))
    expect(await found('Copied.')).toBeInTheDocument()
    expect(await navigator.clipboard.readText()).toBe(WORKER_IPS[0])
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'))
    await user.click(screen.getByRole('button', { name: 'Copy' }))
    expect(await found(/Press Ctrl\+C/)).toBeInTheDocument()
  })
})

describe('a connected key', () => {
  it.each<[Partial<Connection>, string]>([
    [{}, 'Connected'],
    [{ stale: true }, 'Connected, but not up to date'],
    [{ status: 'failing', reason: 'unavailable', stale: true }, 'Sync failing'],
    [{ status: 'blocked', reason: 'ip_mismatch', stale: true }, 'Bybit blocks the sync'],
    [{ status: 'stopped', reason: 'key_rejected', stale: true }, 'Sync stopped'],
    [{ status: 'checking', key_saved_at: ahead(0) }, 'Checking the key'],
  ])('%o reads "%s"', async (changes, title) => {
    renderSection(connected(changes))
    expect(await found(title)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open the account' })).toHaveAttribute(
      'href',
      '/account',
    )
  })

  it('lists the five checks', async () => {
    renderSection(
      connected({
        checks: {
          read_only: true,
          no_withdraw: false,
          personal_key: null,
          ip_bound: true,
          unified: null,
        },
      }),
    )
    const line = async (label: string) => (await found(label)).closest('li')
    expect(await line('Can only read')).toHaveTextContent('Passed')
    expect(await line('Cannot withdraw')).toHaveTextContent('Failed')
    expect(await line("Your own key, not another app's")).toHaveTextContent('Not checked yet')
    expect(await line('Bound to an address')).toHaveTextContent('Passed')
    expect(await line('Unified trading account')).toHaveTextContent('Not checked yet')
  })

  it.each<[string | null, RegExp, boolean]>([
    [null, /No expiry date/, false],
    [ahead(30 * DAY), /, in 30 days$/, false],
    [ahead(10 * DAY), /, in 10 days$/, true],
  ])('shows the expiry %s', async (expires, text, warns) => {
    renderSection(connected({ key_expires_at: expires }))
    expect((await found('Key expiry')).parentElement).toHaveTextContent(text)
    expect(screen.queryByText(/Renew it at Bybit, or replace it here/) !== null).toBe(warns)
  })

  it.each<[string, number, boolean]>([
    ['stopped with a key that expired', -5 * DAY, true],
    ['stopped with a key still in date', 10 * DAY, true],
    ['not yet stopped with a key that expired', -5 * DAY, false],
  ])('%s', async (_, offset, stopped) => {
    renderSection(
      connected({
        key_expires_at: ahead(offset),
        ...(stopped && { status: 'stopped', needs_new_key: true, stale: true }),
      }),
    )
    const row = (await found('Key expiry')).parentElement
    expect(row).toHaveTextContent(offset < 0 ? /expired on \d/ : /in 10 days/)
    expect(screen.queryByText(/Renew it at Bybit/) !== null).toBe(!stopped)
    expect(screen.queryByText(/expires today/)).not.toBeInTheDocument()
  })

  it('does not call old figures connected', async () => {
    renderSection(connected({ last_sync_at: ago(20 * 60_000) }))
    expect(await found('Connected, but not up to date')).toBeInTheDocument()
  })

  it('says when the server cannot be reached', async () => {
    fakeApi({ 'GET /account': [503, { detail: 'Down' }] })
    const client = renderSection(connected())
    expect(await found('Connected')).toBeInTheDocument()
    await client().refetchQueries({ queryKey: accountKeys.status })
    expect(await found('The server cannot be reached')).toBeInTheDocument()
    expect(screen.getByText(/last fully read 2 min ago/)).toBeInTheDocument()
    expect(screen.queryByText('Connected')).not.toBeInTheDocument()
  })

  it('moves the focus into the form and back to the button', async () => {
    const user = userEvent.setup()
    renderSection(connected())
    await user.click(await screen.findByRole('button', { name: 'Replace key' }))
    expect(screen.getByLabelText('API key')).toHaveFocus()
    expect(screen.getByLabelText('Name (optional)')).toHaveValue('Main account')
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Replace key' })).toHaveFocus()
  })

  it('gives the focus back when the dialog is left with Escape', async () => {
    const user = userEvent.setup()
    renderSection(connected())
    const button = await screen.findByRole('button', { name: 'Disconnect' })
    await user.click(button)
    await screen.findByRole('alertdialog')
    await user.keyboard('{Escape}')
    await waitFor(() => expect(button).toHaveFocus())
  })

  it('saves a replacement, announces it and focuses the state of the check', async () => {
    const calls = fakeApi({
      'PUT /account/key': [202, firstCheck()],
      'GET /account': [200, firstCheck()],
    })
    const user = userEvent.setup()
    renderSection(connected())
    await user.click(await screen.findByRole('button', { name: 'Replace key' }))
    const region = screen.getAllByRole('status').find((e) => e.textContent === '')!
    await user.paste('TESTKEYTESTKEY1234')
    await user.click(screen.getByLabelText('API secret'))
    await user.paste('TESTSECRETTESTSECRET123456')
    await user.click(screen.getByRole('button', { name: 'Replace key' }))
    expect(await found('Checking the key')).toBeInTheDocument()
    expect(region).toHaveTextContent('Key saved.')
    const status = screen.getByText('Checking the key').closest('[role="status"]')
    await waitFor(() => expect(status).toHaveFocus())
    expect(form()).not.toBeInTheDocument()
    expect(calls[0]!.body).toMatchObject({ label: 'Main account' })
  })

  it('asks for the status again when saving fails: the key may be stored', async () => {
    const calls = fakeApi({
      'PUT /account/key': [502, { detail: 'Bad gateway' }],
      'GET /account': [200, firstCheck()],
    })
    const user = userEvent.setup()
    renderSection(notConnected)
    await user.click(await screen.findByLabelText('API key'))
    await user.paste('TESTKEYTESTKEY1234')
    await user.click(screen.getByLabelText('API secret'))
    await user.paste('TESTSECRETTESTSECRET123456')
    await user.click(screen.getByRole('button', { name: 'Connect' }))
    expect(await found('Checking the key')).toBeInTheDocument()
    expect(calls.map((c) => c.method)).toEqual(['PUT', 'GET'])
    expect(await found('Key saved.')).toBeInTheDocument()
    expect(screen.queryByText(/Paste it again/)).not.toBeInTheDocument()
    const status = screen.getByText('Checking the key').closest('[role="status"]')
    await waitFor(() => expect(status).toHaveFocus())
  })

  const replaceKey = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await screen.findByRole('button', { name: 'Replace key' }))
    await user.paste('TESTKEYTESTKEY1234')
    await user.click(screen.getByLabelText('API secret'))
    await user.paste('TESTSECRETTESTSECRET123456')
    await user.click(screen.getByRole('button', { name: 'Replace key' }))
  }

  it('treats a replacement as saved when its answer was lost', async () => {
    fakeApi({
      'PUT /account/key': [502, { detail: 'Bad gateway' }],
      'GET /account': [200, firstCheck()],
    })
    const user = userEvent.setup()
    renderSection(connected())
    await replaceKey(user)
    expect(await found('Key saved.')).toBeInTheDocument()
    expect(form()).not.toBeInTheDocument()
    const status = screen.getByText('Checking the key').closest('[role="status"]')
    await waitFor(() => expect(status).toHaveFocus())
  })

  it('says a replacement failed when the old key is still the saved one', async () => {
    const before = connected()
    fakeApi({
      'PUT /account/key': [502, { detail: 'Bad gateway' }],
      'GET /account': [200, before],
    })
    const user = userEvent.setup()
    renderSection(before)
    await replaceKey(user)
    expect(await found(/Paste it again/)).toBeInTheDocument()
    expect(screen.queryByText('Key saved.')).not.toBeInTheDocument()
  })

  it('asks again while the status cannot be read either', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      let asked = 0
      fakeApi({
        'PUT /account/key': [502, { detail: 'Bad gateway' }],
        'GET /account': () => (++asked < 3 ? [503, { detail: 'Down' }] : [200, firstCheck()]),
      })
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTimeAsync })
      renderSection(notConnected)
      await user.click(await screen.findByLabelText('API key'))
      await user.paste('TESTKEYTESTKEY1234')
      await user.click(screen.getByLabelText('API secret'))
      await user.paste('TESTSECRETTESTSECRET123456')
      await user.click(screen.getByRole('button', { name: 'Connect' }))
      await vi.advanceTimersByTimeAsync(8_000)
      expect(await found('Key saved.')).toBeInTheDocument()
      expect(asked).toBe(3)
    } finally {
      vi.useRealTimers()
    }
  })

  it('takes "Key saved." away once the check is over', async () => {
    fakeApi({ 'PUT /account/key': [202, firstCheck()] })
    const user = userEvent.setup()
    const client = renderSection(connected())
    await replaceKey(user)
    expect(await found('Key saved.')).toBeInTheDocument()
    client().setQueryData(
      accountKeys.status,
      connected({ status: 'stopped', reason: 'key_rejected', needs_new_key: true, stale: true }),
    )
    expect(await found('Sync stopped')).toBeInTheDocument()
    expect(screen.queryByText('Key saved.')).not.toBeInTheDocument()
  })

  it('opens and cancels the form to replace the key', async () => {
    const user = userEvent.setup()
    renderSection(connected())
    await user.click(await screen.findByRole('button', { name: 'Replace key' }))
    expect(form()).toBeInTheDocument()
    expect(screen.getByText(/takes the place of the old one/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(form()).not.toBeInTheDocument()
  })

  it('opens the form at once when the sync stopped', async () => {
    renderSection(connected({ status: 'stopped', needs_new_key: true, stale: true }))
    expect(await screen.findByLabelText('API secret')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Replace key' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Cancel' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Connect' })).toBeInTheDocument()
  })

  it('says why no new key can be taken', async () => {
    renderSection({
      ...connected({ status: 'stopped', needs_new_key: true, stale: true }),
      available: false,
    })
    expect(await found(/not set up yet/)).toBeInTheDocument()
    expect(form()).not.toBeInTheDocument()
  })

  it('polls while a new key is checked', async () => {
    fakeApi({ 'GET /account': [200, connected()] })
    renderSection(firstCheck())
    expect(await found('Checking the key')).toBeInTheDocument()
    expect(await screen.findByText('Connected', {}, { timeout: 5000 })).toBeInTheDocument()
  }, 15_000)

  it('asks before disconnecting, then forgets what was read', async () => {
    const calls = fakeApi({ 'DELETE /account': [204] })
    const user = userEvent.setup()
    const client = renderSection(connected())
    await user.click(await screen.findByRole('button', { name: 'Disconnect' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Disconnect Bybit?' })
    expect(dialog).toHaveTextContent('The key still works at Bybit until you delete it there.')
    expect(calls).toHaveLength(0)
    await user.click(within(dialog).getByRole('button', { name: 'Disconnect' }))
    const line = await found('Disconnected. Delete the key at Bybit too.')
    await waitFor(() => expect(line).toHaveFocus())
    expect(form()).toBeInTheDocument()
    expect(calls.filter((c) => c.method !== 'GET')).toEqual([
      { method: 'DELETE', path: '/account', body: undefined },
    ])
    expect(client().getQueryData(accountKeys.positions)).toBeUndefined()
    expect(client().getQueryData(accountKeys.fills)).toBeUndefined()
    await waitFor(() => expect(client().getMutationCache().getAll()).toHaveLength(0))
  })

  it('keeps the dialog open when disconnecting fails', async () => {
    fakeApi({ 'DELETE /account': [503, { detail: 'The database is not reachable.' }] })
    const user = userEvent.setup()
    renderSection(connected())
    await user.click(await screen.findByRole('button', { name: 'Disconnect' }))
    const dialog = await screen.findByRole('alertdialog')
    await user.click(within(dialog).getByRole('button', { name: 'Disconnect' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('not reachable')
    await waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Disconnect' })).toHaveFocus(),
    )
    expect(form()).not.toBeInTheDocument()
  })
})
