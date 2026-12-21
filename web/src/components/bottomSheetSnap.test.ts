import { describe, expect, it } from 'vitest'

import { resolveSnap, snapOffsets } from '@/components/bottomSheetSnap'

const snaps = [0.5, 0.92]
const viewport = 1000
// Offsets: 420 (half) and 0 (tall). Close when y > 420 + 0.25 * 500 = 545.
const at = (y: number, velocity = 0) => resolveSnap({ snaps, viewport, y, velocity })

describe('resolveSnap', () => {
  it('computes offsets from the tallest point', () => {
    const [half, tall] = snapOffsets(snaps, viewport)
    expect(half).toBeCloseTo(420)
    expect(tall).toBe(0)
  })
  it('settles at the nearest snap point', () => {
    expect(at(100)).toBe(1)
    expect(at(300)).toBe(0)
    expect(at(430)).toBe(0)
  })
  it('flicks to the next point up or down', () => {
    expect(at(420, -800)).toBe(1)
    expect(at(0, 800)).toBe(0)
    expect(at(0, -800)).toBe(1)
  })
  it('closes when dragged far enough down', () => {
    expect(at(600)).toBe('close')
    expect(at(540)).toBe(0)
  })
  it('closes on a downward flick from the lowest point', () => {
    expect(at(420, 800)).toBe('close')
  })
  it('works with a single snap point', () => {
    expect(resolveSnap({ snaps: [0.7], viewport, y: 10, velocity: 0 })).toBe(0)
    expect(resolveSnap({ snaps: [0.7], viewport, y: 400, velocity: 0 })).toBe('close')
  })
})
