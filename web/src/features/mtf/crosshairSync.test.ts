import { describe, expect, it, vi } from 'vitest'

import { createCrosshairHub } from '@/features/mtf/crosshairSync'

describe('createCrosshairHub', () => {
  it('delivers a message to every subscriber, the sender included', () => {
    const hub = createCrosshairHub()
    const a = vi.fn()
    const b = vi.fn()
    hub.subscribe(a)
    hub.subscribe(b)
    hub.publish({ source: '1h', time: 100, price: 5 })
    expect(a).toHaveBeenCalledWith({ source: '1h', time: 100, price: 5 })
    expect(b).toHaveBeenCalledTimes(1)
  })

  it('stops delivering after unsubscribe', () => {
    const hub = createCrosshairHub()
    const a = vi.fn()
    const off = hub.subscribe(a)
    off()
    hub.publish({ source: '1h', time: null, price: null })
    expect(a).not.toHaveBeenCalled()
  })
})
