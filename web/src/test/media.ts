/** A fake matchMedia for jsdom, driven by setViewport(). Test code only. */

export interface Viewport {
  width: number
  height: number
  /** A touch screen (pointer: coarse). */
  coarse: boolean
}

export const DEFAULT_VIEWPORT: Viewport = { width: 1440, height: 900, coarse: false }

let viewport: Viewport = DEFAULT_VIEWPORT

interface FakeList {
  query: string
  matches: boolean
  listeners: Set<(event: MediaQueryListEvent) => void>
}

const lists = new Set<FakeList>()

function evaluate(query: string): boolean {
  return query
    .split(/\s+and\s+/)
    .map((part) => part.trim())
    .every((part) => {
      const match = /^\(\s*([\w-]+)\s*(?::\s*([^)]+?)\s*)?\)$/.exec(part)
      if (!match) return false
      const [, feature, value = ''] = match
      const px = parseFloat(value)
      switch (feature) {
        case 'min-width':
          return viewport.width >= px
        case 'max-width':
          return viewport.width <= px
        case 'min-height':
          return viewport.height >= px
        case 'max-height':
          return viewport.height <= px
        case 'orientation':
          return value === (viewport.width > viewport.height ? 'landscape' : 'portrait')
        case 'pointer':
          return value === (viewport.coarse ? 'coarse' : 'fine')
        case 'prefers-reduced-motion':
          return false
        default:
          return false
      }
    })
}

function create(query: string): MediaQueryList {
  const list: FakeList = { query, matches: evaluate(query), listeners: new Set() }
  lists.add(list)
  return {
    get matches() {
      return list.matches
    },
    media: query,
    onchange: null,
    addEventListener: (_type: string, listener: EventListenerOrEventListenerObject) =>
      list.listeners.add(listener as (event: MediaQueryListEvent) => void),
    removeEventListener: (_type: string, listener: EventListenerOrEventListenerObject) =>
      list.listeners.delete(listener as (event: MediaQueryListEvent) => void),
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  } as MediaQueryList
}

/** Installs the fake on window. Called from the test setup file. */
export function installMatchMedia() {
  Object.defineProperty(window, 'matchMedia', { configurable: true, writable: true, value: create })
  setViewport(DEFAULT_VIEWPORT)
}

/**
 * Resizes the fake screen: re-evaluates every query and notifies listeners whose answer changed.
 * Wrap the call in act() when a component is mounted.
 */
export function setViewport(next: Partial<Viewport>) {
  viewport = { ...viewport, ...next }
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: viewport.width })
  Object.defineProperty(window, 'innerHeight', { configurable: true, value: viewport.height })
  for (const list of lists) {
    const matches = evaluate(list.query)
    if (matches === list.matches) continue
    list.matches = matches
    for (const listener of list.listeners) listener({ matches, media: list.query } as never)
  }
}
