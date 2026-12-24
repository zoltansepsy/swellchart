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

  it('returns with the query of the screen it left', async () => {
    act(() => setViewport(PORTRAIT))
    const router = setup('/plans?status=taken')
    await act(async () => setViewport(LANDSCAPE))
    expect(router.state.location.pathname).toBe('/chart')
    await act(async () => setViewport(PORTRAIT))
    const { pathname, search } = router.state.location
    expect(pathname + search).toBe('/plans?status=taken')
  })

  it.each(['/settings', '/settings/bybit'])('leaves %s where it is', async (path) => {
    act(() => setViewport(PORTRAIT))
    const router = setup(path)
    await act(async () => setViewport(LANDSCAPE))
    expect(router.state.location.pathname).toBe(path)
    await act(async () => setViewport(PORTRAIT))
    expect(router.state.location.pathname).toBe(path)
  })

  it('shows the chart for a screen opened from settings while turned', async () => {
    act(() => setViewport(PORTRAIT))
    const router = setup('/settings/risk')
    await act(async () => setViewport(LANDSCAPE))
    await act(() => router.navigate('/plans'))
    expect(router.state.location.pathname).toBe('/chart')
    await act(async () => setViewport(PORTRAIT))
    expect(router.state.location.pathname).toBe('/plans')
  })

  it('stays on settings opened from the turned chart', async () => {
    act(() => setViewport(PORTRAIT))
    const router = setup('/plans')
    await act(async () => setViewport(LANDSCAPE))
    await act(() => router.navigate('/settings/risk'))
    await act(async () => setViewport(PORTRAIT))
    expect(router.state.location.pathname).toBe('/settings/risk')
    // Plans, where the phone was first turned, is forgotten.
    await act(() => router.navigate('/gaps'))
    expect(router.state.location.pathname).toBe('/gaps')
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
