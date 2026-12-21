export type ChartAction =
  | { type: 'cursor'; step: 1 | -1 }
  | { type: 'pan'; dir: 1 | -1 }
  | { type: 'zoom'; dir: 1 | -1 }
  | { type: 'home' }
  | { type: 'end' }
  | { type: 'escape' }

type KeyEventLike = Pick<KeyboardEvent, 'key' | 'shiftKey' | 'ctrlKey' | 'metaKey' | 'altKey'>

/** What a key does on the focused chart, or null. Ctrl, Meta and Alt are left to the browser. */
export function chartKeyAction(e: KeyEventLike): ChartAction | null {
  if (e.ctrlKey || e.metaKey || e.altKey) return null
  switch (e.key) {
    case 'ArrowLeft':
      return e.shiftKey ? { type: 'pan', dir: -1 } : { type: 'cursor', step: -1 }
    case 'ArrowRight':
      return e.shiftKey ? { type: 'pan', dir: 1 } : { type: 'cursor', step: 1 }
    case '+':
    case '=':
      return { type: 'zoom', dir: 1 }
    case '-':
    case '_':
      return { type: 'zoom', dir: -1 }
    case 'Home':
      return { type: 'home' }
    case 'End':
      return { type: 'end' }
    case 'Escape':
      return { type: 'escape' }
    default:
      return null
  }
}
