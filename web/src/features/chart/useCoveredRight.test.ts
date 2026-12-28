import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { useUi } from '@/stores/ui'
import { resetStores } from '@/test/fixtures'

import { coveredWidth, usePanelRem } from './useCoveredRight'

beforeEach(resetStores)

describe('usePanelRem', () => {
  it('gives the width of the panel that is open in each layout', () => {
    const { result } = renderHook(() => usePanelRem())
    const at = (state: Partial<ReturnType<typeof useUi.getState>>) => {
      act(() =>
        useUi.setState({ inspectorOpen: false, sidePanel: 'closed', copilotOpen: false, ...state }),
      )
      return result.current
    }
    expect(at({ layoutMode: 'desktop' })).toBe(0)
    expect(at({ layoutMode: 'desktop', inspectorOpen: true })).toBe(20)
    expect(at({ layoutMode: 'desktop', inspectorOpen: true, copilotOpen: true })).toBe(28)
    expect(at({ layoutMode: 'tablet', sidePanel: 'details' })).toBe(20)
    expect(at({ layoutMode: 'tablet', inspectorOpen: true })).toBe(0)
    expect(at({ layoutMode: 'tablet', copilotOpen: true })).toBe(24)
    expect(at({ layoutMode: 'phone', copilotOpen: true })).toBe(0)
  })
})

describe('coveredWidth', () => {
  it('is what the panel takes of the screen', () => {
    expect(coveredWidth({ left: 300, right: 1440 }, 1440, 320)).toBe(320)
    expect(coveredWidth({ left: 300, right: 1100 }, 1440, 320)).toBe(0)
    expect(coveredWidth({ left: 300, right: 1440 }, 1440, 0)).toBe(0)
  })

  it('leaves a screen under the panel when too little would be left of it', () => {
    expect(coveredWidth({ left: 768, right: 1440 }, 1440, 320)).toBe(0)
  })
})
