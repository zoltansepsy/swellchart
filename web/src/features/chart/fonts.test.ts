import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { LabelLayer, type LabelHost } from '@/features/chart/overlays/labels/LabelLayer'

/** What the canvas says a text measures: the fallback font's width, then the web font's. */
let width = 40
const listeners = new Set<() => void>()
const fontArrives = () => {
  width = 60
  for (const listener of listeners) listener()
}

beforeEach(() => {
  width = 40
  listeners.clear()
  Object.defineProperty(document, 'fonts', {
    configurable: true,
    value: {
      addEventListener: (_: 'loadingdone', f: () => void) => listeners.add(f),
      removeEventListener: (_: 'loadingdone', f: () => void) => listeners.delete(f),
    },
  })
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
    measureText: () => ({ width }),
  } as unknown as CanvasRenderingContext2D)
})
afterEach(() => {
  Reflect.deleteProperty(document, 'fonts')
  vi.restoreAllMocks()
})

describe('a web font that arrives after the labels were measured', () => {
  it('has the chart’s labels measured again, until the last label is gone', () => {
    const series = { attachPrimitive: vi.fn(), detachPrimitive: vi.fn() }
    const layer = new LabelLayer({ series } as unknown as LabelHost)
    const requestUpdate = vi.fn()
    layer.attached({ requestUpdate })
    const remeasure = vi.spyOn(layer, 'remeasure')
    fontArrives()
    expect(remeasure).toHaveBeenCalled()
    layer.detached()
    expect(listeners.size).toBe(0)
  })
})
