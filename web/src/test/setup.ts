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

  afterEach(() => {
    cleanup()
    localStorage.clear()
    setViewport(DEFAULT_VIEWPORT)
  })
}
