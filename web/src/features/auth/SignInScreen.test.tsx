import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { SignInScreen } from '@/features/auth/SignInScreen'

vi.mock('@/lib/supabase', () => ({
  supabase: {
    auth: {
      getSession: async () => ({ data: { session: null } }),
      signInWithPassword: async () => ({ error: null }),
      mfa: {
        getAuthenticatorAssuranceLevel: async () => ({
          data: { currentLevel: 'aal2' },
          error: null,
        }),
      },
    },
  },
}))

describe('SignInScreen', () => {
  it('goes back to the alert link it was reached from', async () => {
    const router = createMemoryRouter(
      [
        { path: '/sign-in', element: <SignInScreen /> },
        { path: '/plans', element: <p>plans</p> },
      ],
      { initialEntries: [{ pathname: '/sign-in', state: { from: '/plans?plan=101' } }] },
    )
    render(<RouterProvider router={router} />)
    await userEvent.type(screen.getByLabelText('Email'), 'friend@example.com')
    await userEvent.type(screen.getByLabelText('Password'), 'not-a-real-one')
    await userEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(await screen.findByText('plans')).toBeInTheDocument()
    expect(router.state.location.search).toBe('?plan=101')
  })
})
