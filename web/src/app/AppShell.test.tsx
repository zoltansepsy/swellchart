import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { beforeEach, describe, expect, it } from 'vitest'

import { AppShell } from '@/app/AppShell'
import { appScreens } from '@/app/router'
import { useUi } from '@/stores/ui'

function renderAt(path: string) {
  const router = createMemoryRouter([{ path: '/', element: <AppShell />, children: appScreens }], {
    initialEntries: [path],
  })
  render(
    <QueryClientProvider client={new QueryClient()}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  )
  return router
}

describe('AppShell', () => {
  beforeEach(() => useUi.setState({ timeframe: '1d', showGaps: true }))

  it('shows the screen for the current route', async () => {
    renderAt('/gaps')
    expect(await screen.findByRole('heading', { name: 'No gaps yet' })).toBeInTheDocument()
  })

  it('navigates between screens', async () => {
    const router = renderAt('/gaps')
    const nav = await screen.findByRole('navigation', { name: 'Screens' })
    await userEvent.click(nav.querySelector('a[href="/plans"]')!)
    // Screens load lazily, so the navigation completes once the heading appears.
    expect(await screen.findByRole('heading', { name: 'No trade plans yet' })).toBeInTheDocument()
    expect(router.state.location.pathname).toBe('/plans')
  })

  it('switches timeframe with the number keys and toggles gaps with G', async () => {
    renderAt('/gaps')
    await screen.findByRole('heading', { name: 'No gaps yet' })
    await userEvent.keyboard('3')
    expect(useUi.getState().timeframe).toBe('4h')
    expect(screen.getByRole('radio', { name: '4h' })).toHaveAttribute('aria-checked', 'true')
    await userEvent.keyboard('g')
    expect(useUi.getState().showGaps).toBe(false)
  })
})
