import { describe, expect, it } from 'vitest'

import { coveredWidth } from './useCoveredRight'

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
