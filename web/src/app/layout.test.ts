import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { useLayout } from '@/app/layout'
import { setViewport } from '@/test/media'

describe('useLayout', () => {
  it.each([
    [{ width: 390, height: 844 }, 'phone', false],
    [{ width: 1024, height: 768 }, 'tablet', false],
    [{ width: 1440, height: 900 }, 'desktop', false],
    [{ width: 844, height: 390, coarse: true }, 'phone', true],
    [{ width: 900, height: 400, coarse: false }, 'tablet', false],
  ] as const)('%j → %s (fullscreen chart: %s)', (viewport, mode, fullscreenChart) => {
    act(() => setViewport(viewport))
    const { result } = renderHook(() => useLayout())
    expect(result.current).toEqual({ mode, fullscreenChart })
  })

  it('follows the viewport as it changes', () => {
    act(() => setViewport({ width: 390, height: 844, coarse: true }))
    const { result } = renderHook(() => useLayout())
    expect(result.current.mode).toBe('phone')
    act(() => setViewport({ width: 844, height: 390 }))
    expect(result.current).toEqual({ mode: 'phone', fullscreenChart: true })
    act(() => setViewport({ width: 1440, height: 900, coarse: false }))
    expect(result.current.mode).toBe('desktop')
  })

  it('lets an override win', () => {
    const { result } = renderHook(() => useLayout({ mode: 'tablet', fullscreenChart: false }))
    expect(result.current.mode).toBe('tablet')
  })
})
