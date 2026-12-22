import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider, useLocation } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { RequireAuth } from '@/features/auth/RequireAuth'

vi.mock('@/lib/supabase', () => ({ supabase: { auth: {} } }))
vi.mock('@/features/auth/session', () => ({
  useAuth: () => ({ loading: false, session: null, verified: false }),
}))

function SignIn() {
  const state = useLocation().state as { from?: string } | null
  return <p>{state?.from}</p>
}

describe('RequireAuth', () => {
  it('sends an alert link to sign-in with its query, to come back to', async () => {
    const router = createMemoryRouter(
      [
        { element: <RequireAuth />, children: [{ path: '/plans', element: <p>plans</p> }] },
        { path: '/sign-in', element: <SignIn /> },
      ],
      { initialEntries: ['/plans?plan=101'] },
    )
    render(<RouterProvider router={router} />)
    expect(await screen.findByText('/plans?plan=101')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sign-in')
  })
})
