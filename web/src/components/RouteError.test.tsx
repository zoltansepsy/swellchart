import { render, screen } from '@testing-library/react'
import { createMemoryRouter, Outlet, RouterProvider } from 'react-router'
import { describe, expect, it, vi } from 'vitest'

import { RouteError } from '@/components/RouteError'

function Boom(): never {
  throw new Error('chart exploded')
}

describe('RouteError', () => {
  it('replaces only the screen that threw, and offers a reload', () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const router = createMemoryRouter(
      [
        {
          path: '/',
          element: (
            <div>
              <nav>shell</nav>
              <Outlet />
            </div>
          ),
          children: [
            { errorElement: <RouteError />, children: [{ path: 'chart', Component: Boom }] },
          ],
        },
      ],
      { initialEntries: ['/chart'] },
    )
    render(<RouterProvider router={router} />)
    expect(screen.getByText('shell')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('This screen hit a problem')
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })
})
