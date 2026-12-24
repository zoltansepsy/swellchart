import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { routes } from '@/app/router'

vi.mock('@/lib/supabase', () => ({
  supabase: {
    auth: { getSession: () => Promise.resolve({ data: { session: null } }) },
  },
}))
vi.mock('@/features/auth/session', () => ({
  useAuth: () => ({ loading: false, session: null, verified: false }),
}))

afterEach(() => vi.restoreAllMocks())

describe('routes', () => {
  it('sends a signed-out visitor to sign-in, to come back, through the lazy modules', async () => {
    const warn = vi.spyOn(console, 'warn')
    const router = createMemoryRouter(routes, { initialEntries: ['/plans?plan=7'] })
    render(<RouterProvider router={router} />)

    // The empty screen shows while the code is on its way.
    expect(document.querySelector('[aria-busy="true"]')).not.toBeNull()
    expect(await screen.findByLabelText('Email')).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/sign-in')
    expect(router.state.location.state).toEqual({ from: '/plans?plan=7' })
    expect(warn.mock.calls.flat().join(' ')).not.toMatch(/HydrateFallback/)
  })

  it('opens sign-in without a warning about a missing fallback', async () => {
    const warn = vi.spyOn(console, 'warn')
    render(<RouterProvider router={createMemoryRouter(routes, { initialEntries: ['/sign-in'] })} />)
    expect(await screen.findByLabelText('Email')).toBeInTheDocument()
    expect(warn.mock.calls.flat().join(' ')).not.toMatch(/HydrateFallback/)
  })
})
