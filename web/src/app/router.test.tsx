import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { routes } from '@/app/router'

vi.mock('@/features/auth/SignInScreen', () => {
  throw new Error('Failed to fetch dynamically imported module')
})

describe('routes', () => {
  it('offers a reload when the sign-in screen does not load', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    vi.spyOn(console, 'warn').mockImplementation(() => {})
    render(<RouterProvider router={createMemoryRouter(routes, { initialEntries: ['/sign-in'] })} />)
    expect(await screen.findByText('This screen hit a problem')).toBeInTheDocument()
  })
})
