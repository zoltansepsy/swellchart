import '@testing-library/jest-dom/vitest'
import { cleanup, configure } from '@testing-library/react'
import { afterEach } from 'vitest'

import { DEFAULT_VIEWPORT, installMatchMedia, setViewport } from '@/test/media'

// Lazy parts on a loaded machine can take longer than the default second.
configure({ asyncUtilTimeout: 3000 })

// Files marked `@vitest-environment node` have no window; the rest get jsdom plus these stubs
// for browser APIs that Radix, cmdk and the layout hooks use.
if (typeof window !== 'undefined') {
  installMatchMedia()
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  globalThis.ResizeObserver ??= ResizeObserverStub
  Element.prototype.scrollIntoView ??= () => {}
  Element.prototype.hasPointerCapture ??= () => false
  Element.prototype.setPointerCapture ??= () => {}
  Element.prototype.releasePointerCapture ??= () => {}
  // jsdom lays nothing out: with a 0 × 0 page and a 0 × 0 ?, every hint's card would count as
  // scrolled out of sight (`hideWhenDetached`) and be hidden.
  const rect = Element.prototype.getBoundingClientRect
  Element.prototype.getBoundingClientRect = function () {
    return this.hasAttribute('data-hint') ? new DOMRect(16, 16, 14, 14) : rect.call(this)
  }
  Object.defineProperties(document.documentElement, {
    clientWidth: { configurable: true, get: () => window.innerWidth },
    clientHeight: { configurable: true, get: () => window.innerHeight },
  })

  afterEach(() => {
    cleanup()
    localStorage.clear()
    setViewport(DEFAULT_VIEWPORT)
  })
}
