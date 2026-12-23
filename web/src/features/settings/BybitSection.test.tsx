import type { QueryClient } from '@tanstack/react-query'
import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import type { Account, Connection } from '@/lib/account'
import {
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
    [['203.0.113.10'], 'Server address', /to this address/],
    [['203.0.113.10', '203.0.113.11'], 'Server addresses', /to all of these addresses/],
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
    expect((await found('Key expires')).parentElement).toHaveTextContent(text)
    expect(screen.queryByText(/Renew it at Bybit, or replace it here/) !== null).toBe(warns)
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
    expect(await found('Disconnected. Delete the key at Bybit too.')).toBeInTheDocument()
    expect(form()).toBeInTheDocument()
    expect(calls).toEqual([{ method: 'DELETE', path: '/account', body: undefined }])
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
    expect(form()).not.toBeInTheDocument()
  })
})
