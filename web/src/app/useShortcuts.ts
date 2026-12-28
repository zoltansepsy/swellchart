import { useEffect } from 'react'

import { showHelp, useHelp } from '@/features/help/helpStore'
import { isBitcoin } from '@/features/instruments/instruments'
import { TIMEFRAMES, useUi } from '@/stores/ui'

export type Shortcut =
  | { kind: 'timeframe'; index: number }
  | { kind: 'cycle'; step: 1 | -1 }
  | { kind: 'overlay'; overlay: 'gaps' | 'fvgs' }
  | { kind: 'help' }

/** The keys, in one place: the help panel lists them from here. */
export const KEY_BINDINGS = {
  /** In the order of `TIMEFRAMES`. */
  timeframes: ['1', '2', '3', '4', '5'],
  cycle: { '[': -1, ']': 1 },
  overlays: { g: 'gaps', f: 'fvgs' },
  help: '?',
} as const

/**
 * Text fields, and the widgets that take letter typeahead (Radix Select's list box, menus and
 * combo boxes): a G typed to pick "GC" must not also toggle gaps.
 */
function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) ||
      target.closest(
        '[contenteditable="true"], [role="listbox"], [role="menu"], [role="combobox"]',
      ) !== null)
  )
}

/** The shortcut a key press stands for, or null (spec: Interaction). */
export function shortcutFor(event: KeyboardEvent): Shortcut | null {
  if (event.isComposing || event.metaKey) return null
  // AltGr reports Ctrl+Alt on Windows; allowing it keeps [ and ] working on Hungarian or German
  // layouts, where they are typed with AltGr.
  if ((event.ctrlKey || event.altKey) && !event.getModifierState('AltGraph')) return null
  if (isTyping(event.target)) return null

  // What was typed decides first, so [ and ] typed with AltGr on any layout still cycle.
  const { key } = event
  const { timeframes, cycle, overlays, help } = KEY_BINDINGS
  const index = (timeframes as readonly string[]).indexOf(key)
  if (index !== -1) return { kind: 'timeframe', index }
  if (key === help) return { kind: 'help' }
  if (key === '[' || key === ']') return { kind: 'cycle', step: cycle[key] }
  const lower = key.toLowerCase()
  if (lower === 'g' || lower === 'f') return { kind: 'overlay', overlay: overlays[lower] }
  // AZERTY types its digits with Shift, so the key is '&' or 'é'; the physical key still says
  // which digit it is. Not with AltGr (that types [ ] { } and other symbols), and not for the
  // numpad (with NumLock on the key is already a digit, with it off the keys are arrows).
  if (!event.getModifierState('AltGraph')) {
    const digit = /^Digit([1-5])$/.exec(event.code)
    if (digit) return { kind: 'timeframe', index: Number(digit[1]) - 1 }
  }
  return null
}

/** Wires 1 to 5, [ and ], G and F to the UI store, and ? to the help panel. */
export function useShortcuts() {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      // Also after its code failed to load, when the focus is on the dialog and not in a field.
      // The chart behind the help panel does not change while it is read.
      if (useUi.getState().paletteOpen || useHelp.getState().open) return
      const shortcut = shortcutFor(event)
      if (!shortcut) return
      const ui = useUi.getState()
      if (shortcut.kind === 'help') showHelp()
      else if (shortcut.kind === 'timeframe') {
        const timeframe = TIMEFRAMES[shortcut.index]
        if (timeframe) ui.setTimeframe(timeframe)
      } else if (shortcut.kind === 'cycle') ui.cycleScenario(shortcut.step)
      else if (shortcut.overlay === 'gaps') ui.toggleGaps()
      // Not offered for other markets, so the key does nothing there either.
      else if (ui.instrument === null || isBitcoin(ui.instrument)) ui.toggleFvgs()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
