import { act, render } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { describe, expect, it } from 'vitest'

import { useLayout } from '@/app/layout'
import { useLandscapeChart } from '@/app/useLandscapeChart'
import { setViewport } from '@/test/media'

function Probe() {
  useLandscapeChart(useLayout().fullscreenChart)
  return null
}

function setup(path: string) {
  const router = createMemoryRouter([{ path: '*', element: <Probe /> }], { initialEntries: [path] })
  render(<RouterProvider router={router} />)
  return router
}

const PORTRAIT = { width: 390, height: 844, coarse: true }
const LANDSCAPE = { width: 844, height: 390, coarse: true }

describe('useLandscapeChart', () => {
  it('opens the chart in landscape and returns in portrait', async () => {
    act(() => setViewport(PORTRAIT))
    const router = setup('/plans')
    await act(async () => {})
    expect(router.state.location.pathname).toBe('/plans')
    await act(async () => setViewport(LANDSCAPE))
    expect(router.state.location.pathname).toBe('/chart')
    await act(async () => setViewport(PORTRAIT))
    expect(router.state.location.pathname).toBe('/plans')
  })

  it('does not navigate when already on the chart', async () => {
    act(() => setViewport(PORTRAIT))
    const router = setup('/chart')
    await act(async () => setViewport(LANDSCAPE))
    await act(async () => setViewport(PORTRAIT))
    expect(router.state.location.pathname).toBe('/chart')
    expect(router.state.historyAction).toBe('POP')
  })
})
