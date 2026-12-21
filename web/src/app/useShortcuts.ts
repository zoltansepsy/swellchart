import { useEffect } from 'react'

import { TIMEFRAMES, useUi } from '@/stores/ui'

export type Shortcut =
  | { kind: 'timeframe'; index: number }
  | { kind: 'cycle'; step: 1 | -1 }
  | { kind: 'overlay'; overlay: 'gaps' | 'fvgs' }

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) ||
      target.closest('[contenteditable="true"]') !== null)
  )
}

/** The shortcut a key press stands for, or null (spec: Interaction). */
export function shortcutFor(event: KeyboardEvent): Shortcut | null {
  if (event.isComposing || event.metaKey) return null
  // AltGr reports Ctrl+Alt on Windows; allowing it keeps [ and ] working on Hungarian or German
  // layouts, where they are typed with AltGr.
  if ((event.ctrlKey || event.altKey) && !event.getModifierState('AltGraph')) return null
  if (isTyping(event.target)) return null

  if (/^[1-5]$/.test(event.key)) return { kind: 'timeframe', index: Number(event.key) - 1 }
  // AZERTY keyboards type digits with Shift; the physical key still says which one it is.
  const digit = /^(?:Digit|Numpad)([1-5])$/.exec(event.code)
  if (digit) return { kind: 'timeframe', index: Number(digit[1]) - 1 }
  if (event.key === '[') return { kind: 'cycle', step: -1 }
  if (event.key === ']') return { kind: 'cycle', step: 1 }
  const key = event.key.toLowerCase()
  if (key === 'g') return { kind: 'overlay', overlay: 'gaps' }
  if (key === 'f') return { kind: 'overlay', overlay: 'fvgs' }
  return null
}

/** Wires 1 to 5, [ and ], G and F to the UI store. */
export function useShortcuts() {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const shortcut = shortcutFor(event)
      if (!shortcut) return
      const ui = useUi.getState()
      if (shortcut.kind === 'timeframe') {
        const timeframe = TIMEFRAMES[shortcut.index]
        if (timeframe) ui.setTimeframe(timeframe)
      } else if (shortcut.kind === 'cycle') ui.cycleScenario(shortcut.step)
      else if (shortcut.overlay === 'gaps') ui.toggleGaps()
      else ui.toggleFvgs()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
