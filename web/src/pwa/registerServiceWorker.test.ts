import { describe, expect, it, vi } from 'vitest'

import { registerServiceWorker } from '@/pwa/registerServiceWorker'

describe('registerServiceWorker', () => {
  const nav = () => ({ serviceWorker: { register: vi.fn().mockResolvedValue({}) } })

  it('registers after load in production', () => {
    const navigator = nav()
    registerServiceWorker(navigator as never, true)
    window.dispatchEvent(new Event('load'))
    expect(navigator.serviceWorker.register).toHaveBeenCalledWith('/sw.js', {
      scope: '/',
      updateViaCache: 'none',
    })
  })

  it('does nothing in development or without support', () => {
    const navigator = nav()
    registerServiceWorker(navigator as never, false)
    registerServiceWorker({} as never, true)
    window.dispatchEvent(new Event('load'))
    expect(navigator.serviceWorker.register).not.toHaveBeenCalled()
  })
})
