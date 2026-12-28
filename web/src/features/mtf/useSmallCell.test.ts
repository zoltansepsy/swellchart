import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { useSmallCell } from './useSmallCell'

afterEach(() => vi.unstubAllGlobals())

describe('useSmallCell', () => {
  it('is small under either limit, and not before the cell has a size', () => {
    let measure = () => {}
    vi.stubGlobal(
      'ResizeObserver',
      class {
        constructor(callback: () => void) {
          measure = callback
        }
        observe() {}
        disconnect() {}
      },
    )
    const size = { width: 0, height: 0 }
    const cell = document.createElement('div')
    Object.defineProperties(cell, {
      clientWidth: { get: () => size.width },
      clientHeight: { get: () => size.height },
    })
    const { result } = renderHook(() => useSmallCell(cell))
    const at = (width: number, height: number) => {
      Object.assign(size, { width, height })
      act(() => measure())
      return result.current
    }
    expect(at(0, 0)).toBe(false)
    expect(at(600, 280)).toBe(false)
    expect(at(599, 400)).toBe(true)
    expect(at(900, 279)).toBe(true)
  })
})
