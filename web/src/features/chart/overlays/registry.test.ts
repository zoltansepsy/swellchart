import { describe, expect, it, vi } from 'vitest'

import { createRegistry } from '@/features/chart/overlays/registry'

describe('createRegistry', () => {
  it('sets, deletes and notifies, with a new snapshot on every change', () => {
    const registry = createRegistry<string, number>()
    const listener = vi.fn()
    const off = registry.subscribe(listener)
    const empty = registry.getSnapshot()
    registry.set('a', 1)
    const one = registry.getSnapshot()
    expect(one).not.toBe(empty)
    expect(one.get('a')).toBe(1)
    registry.set('a', 2)
    expect(registry.getSnapshot()).not.toBe(one)
    registry.delete('missing')
    expect(listener).toHaveBeenCalledTimes(2)
    registry.delete('a')
    expect(registry.getSnapshot().size).toBe(0)
    expect(listener).toHaveBeenCalledTimes(3)
    off()
    registry.set('b', 1)
    expect(listener).toHaveBeenCalledTimes(3)
  })
})
