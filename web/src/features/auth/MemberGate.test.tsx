import { AuthApiError } from '@supabase/supabase-js'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Me } from '@/features/auth/me'
import { MemberGate } from '@/features/auth/RequireAuth'
import { supabase } from '@/lib/supabase'

const member: Me = {
  user_id: '22222222-2222-4222-8222-222222222222',
  email: 'friend@example.com',
  display_name: 'Friend',
  role: 'trader',
  must_change_password: false,
}

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })
}

function renderGate() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(
    [{ element: <MemberGate />, children: [{ path: '/', element: <h1>The app</h1> }] }],
    { initialEntries: ['/'] },
  )
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
}

describe('MemberGate', () => {
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.restoreAllMocks()
  })

  it('lets a member who has set their password through', async () => {
    fetchMock.mockResolvedValue(json(200, member))
    renderGate()
    expect(await screen.findByRole('heading', { name: 'The app' })).toBeInTheDocument()
  })

  it('tells a signed-in user who is not a member that they have no access', async () => {
    fetchMock.mockResolvedValue(json(403, { detail: 'This account has no access to Swellchart' }))
    renderGate()
    expect(await screen.findByRole('heading', { name: 'No access' })).toBeInTheDocument()
    expect(screen.queryByRole('heading', { name: 'The app' })).not.toBeInTheDocument()
  })

  it('asks a user whose session ended on the server to sign in again', async () => {
    const signOut = vi.spyOn(supabase.auth, 'signOut').mockResolvedValue({ error: null })
    fetchMock.mockResolvedValue(json(401, { detail: 'Sign in required' }))
    renderGate()
    expect(await screen.findByRole('heading', { name: 'Signed out' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(signOut).toHaveBeenCalled()
  })

  it('asks for a new password first, then lets the user in', async () => {
    const updateUser = vi
      .spyOn(supabase.auth, 'updateUser')
      .mockResolvedValue({ data: { user: null }, error: null } as never)
    fetchMock
      .mockResolvedValueOnce(json(200, { ...member, must_change_password: true }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(json(200, member))
    renderGate()

    await screen.findByRole('heading', { name: 'Choose your password' })
    await userEvent.type(screen.getByLabelText('New password'), 'short')
    await userEvent.type(screen.getByLabelText('Repeat it'), 'short')
    await userEvent.click(screen.getByRole('button', { name: 'Save password' }))
    expect(screen.getByRole('alert')).toHaveTextContent('at least 12 characters')
    expect(updateUser).not.toHaveBeenCalled()

    await userEvent.clear(screen.getByLabelText('New password'))
    await userEvent.clear(screen.getByLabelText('Repeat it'))
    await userEvent.type(screen.getByLabelText('New password'), 'a long new password')
    await userEvent.type(screen.getByLabelText('Repeat it'), 'a long new password')
    await userEvent.click(screen.getByRole('button', { name: 'Save password' }))

    expect(await screen.findByRole('heading', { name: 'The app' })).toBeInTheDocument()
    expect(updateUser).toHaveBeenCalledWith({ password: 'a long new password' })
    const [url, init] = fetchMock.mock.calls[1]!
    expect(String(url)).toMatch(/\/me\/password-changed$/)
    expect(init?.method).toBe('POST')
  })

  it('finishes on retry when the password was saved but the confirmation failed', async () => {
    const updateUser = vi
      .spyOn(supabase.auth, 'updateUser')
      .mockResolvedValueOnce({ data: { user: null }, error: null } as never)
      .mockResolvedValueOnce({
        data: { user: null },
        error: new AuthApiError('New password should be different', 422, 'same_password'),
      } as never)
    fetchMock
      .mockResolvedValueOnce(json(200, { ...member, must_change_password: true }))
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(json(200, member))
    renderGate()

    await screen.findByRole('heading', { name: 'Choose your password' })
    await userEvent.type(screen.getByLabelText('New password'), 'a long new password')
    await userEvent.type(screen.getByLabelText('Repeat it'), 'a long new password')
    await userEvent.click(screen.getByRole('button', { name: 'Save password' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to fetch')

    await userEvent.click(screen.getByRole('button', { name: 'Save password' }))
    expect(await screen.findByRole('heading', { name: 'The app' })).toBeInTheDocument()
    expect(updateUser).toHaveBeenCalledTimes(2)
  })
})
