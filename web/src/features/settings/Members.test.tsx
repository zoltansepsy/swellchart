import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { SettingsHarness } from '@/test/SettingsHarness'
import { members } from '@/test/settingsFixtures'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const renderMembers = () => render(<SettingsHarness path="/settings/members" role="admin" />)

describe('members', () => {
  it('lists members with actions only for other traders', async () => {
    renderMembers()
    expect(await screen.findByText('Owner')).toBeInTheDocument()
    expect(screen.getByText('You')).toBeInTheDocument()
    expect(screen.getByText('Waiting for first sign-in')).toBeInTheDocument()
    expect(screen.getAllByRole('button', { name: /^Reset sign-in for/ })).toHaveLength(2)
    expect(
      screen.queryByRole('button', { name: 'Reset sign-in for Owner' }),
    ).not.toBeInTheDocument()
    expect(screen.getByText(/swellchart-admin command/)).toBeInTheDocument()
  })

  it('invites a member and shows the one-time password once', async () => {
    const calls = fakeApi({
      'POST /admin/users': [
        201,
        {
          ...members[1],
          user_id: 'new-1',
          email: 'x@example.com',
          temporary_password: 'Tmp-Pass-123',
        },
      ],
      'GET /admin/users': [200, members],
    })
    const user = userEvent.setup()
    renderMembers()
    await user.click(await screen.findByRole('button', { name: 'Invite member' }))
    const dialog = await screen.findByRole('dialog', { name: 'Invite member' })
    await user.type(within(dialog).getByLabelText('Email'), 'x@example.com')
    await user.click(within(dialog).getByRole('button', { name: 'Create invitation' }))
    const password = await within(dialog).findByLabelText(/One-time password for/)
    expect(password).toHaveValue('Tmp-Pass-123')
    expect(calls[0]).toEqual({
      method: 'POST',
      path: '/admin/users',
      body: { email: 'x@example.com', role: 'trader', display_name: null },
    })
    await user.click(within(dialog).getByRole('button', { name: 'Copy' }))
    expect(await within(dialog).findByText('Copied')).toBeInTheDocument()
    expect(await navigator.clipboard.readText()).toBe('Tmp-Pass-123')
    // It cannot be dismissed by Escape.
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Done' }))
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument())
    // Reopening shows an empty form: the password is gone.
    await user.click(screen.getByRole('button', { name: 'Invite member' }))
    const again = await screen.findByRole('dialog', { name: 'Invite member' })
    expect(within(again).getByLabelText('Email')).toHaveValue('')
    expect(screen.queryByDisplayValue('Tmp-Pass-123')).not.toBeInTheDocument()
  })

  it('warns when the invited member is an admin', async () => {
    renderMembers()
    await userEvent.click(await screen.findByRole('button', { name: 'Invite member' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByRole('radio', { name: 'Trader' })).toBeChecked()
    await userEvent.click(within(dialog).getByRole('radio', { name: 'Admin' }))
    expect(
      within(dialog).getByText(/Admins can only be reset or removed from the command line/),
    ).toBeInTheDocument()
  })

  it('shows a refused invitation in the dialog', async () => {
    fakeApi({ 'POST /admin/users': [409, { detail: 'That email is already a member' }] })
    renderMembers()
    await userEvent.click(await screen.findByRole('button', { name: 'Invite member' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Email'), 'friend@example.com')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create invitation' }))
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('already a member')
  })

  it('shows an email problem under the email field', async () => {
    fakeApi({
      'POST /admin/users': [
        422,
        { detail: [{ type: 'value_error', loc: ['body', 'email'], msg: 'bad' }] },
      ],
    })
    renderMembers()
    await userEvent.click(await screen.findByRole('button', { name: 'Invite member' }))
    const dialog = await screen.findByRole('dialog')
    await userEvent.type(within(dialog).getByLabelText('Email'), 'nope')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Create invitation' }))
    expect(await within(dialog).findByText('Enter a valid email address')).toBeInTheDocument()
  })

  it('resets a sign-in after confirming and shows the new password', async () => {
    const calls = fakeApi({
      'POST /admin/users/trader-2/reset': [200, { temporary_password: 'Reset-Pass-9' }],
      'GET /admin/users': [200, members],
    })
    renderMembers()
    await userEvent.click(await screen.findByRole('button', { name: 'Reset sign-in for Friend' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Reset sign-in for Friend?' })
    expect(calls).toHaveLength(0)
    await userEvent.click(within(dialog).getByRole('button', { name: 'Reset sign-in' }))
    expect(await screen.findByDisplayValue('Reset-Pass-9')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Done' }))
    await waitFor(() => expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument())
    expect(screen.queryByDisplayValue('Reset-Pass-9')).not.toBeInTheDocument()
  })

  it('removes a member after confirming and refetches the list', async () => {
    const calls = fakeApi({
      'DELETE /admin/users/trader-3': [204],
      'GET /admin/users': [200, members.filter((m) => m.user_id !== 'trader-3')],
    })
    renderMembers()
    await userEvent.click(await screen.findByRole('button', { name: 'Remove new@example.com' }))
    const dialog = await screen.findByRole('alertdialog', { name: 'Remove new@example.com?' })
    expect(dialog).toHaveTextContent('It cannot be undone.')
    await userEvent.click(within(dialog).getByRole('button', { name: 'Remove member' }))
    await waitFor(() => expect(calls.map((c) => c.method)).toEqual(['DELETE', 'GET']))
    await waitFor(() =>
      expect(screen.queryByText('Waiting for first sign-in')).not.toBeInTheDocument(),
    )
  })

  it('ignores closing while an invitation is being created', async () => {
    fakeApi({ 'POST /admin/users': () => new Promise(() => {}) })
    const user = userEvent.setup()
    renderMembers()
    await user.click(await screen.findByRole('button', { name: 'Invite member' }))
    const dialog = await screen.findByRole('dialog', { name: 'Invite member' })
    await user.type(within(dialog).getByLabelText('Email'), 'x@example.com')
    await user.click(within(dialog).getByRole('button', { name: 'Create invitation' }))
    await waitFor(() =>
      expect(within(dialog).getByRole('button', { name: /Create invitation/ })).toBeDisabled(),
    )
    await user.keyboard('{Escape}')
    expect(screen.getByRole('dialog', { name: 'Invite member' })).toBeInTheDocument()
    expect(within(dialog).queryByRole('button', { name: 'Close' })).not.toBeInTheDocument()
  })

  it('ignores closing while a reset is running', async () => {
    fakeApi({ 'POST /admin/users/trader-2/reset': () => new Promise(() => {}) })
    const user = userEvent.setup()
    renderMembers()
    await user.click(await screen.findByRole('button', { name: 'Reset sign-in for Friend' }))
    const dialog = await screen.findByRole('alertdialog')
    await user.click(within(dialog).getByRole('button', { name: 'Reset sign-in' }))
    await waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled(),
    )
    await user.keyboard('{Escape}')
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  })

  it('ignores closing while a removal is running', async () => {
    fakeApi({ 'DELETE /admin/users/trader-2': () => new Promise(() => {}) })
    const user = userEvent.setup()
    renderMembers()
    await user.click(await screen.findByRole('button', { name: 'Remove Friend' }))
    const dialog = await screen.findByRole('alertdialog')
    await user.click(within(dialog).getByRole('button', { name: 'Remove member' }))
    await waitFor(() =>
      expect(within(dialog).getByRole('button', { name: 'Cancel' })).toBeDisabled(),
    )
    await user.keyboard('{Escape}')
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
  })
})
