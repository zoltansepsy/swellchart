/**
 * Whether the help panel is open and at which word. Part of the entry script, so it stays small:
 * the panel itself is loaded when first opened.
 */
import { create } from 'zustand'

import type { TermKey } from '@/features/help/terms'

/** Where the focus goes when the panel closes. */
export type HelpFocus = 'back' | 'main' | 'copilot'

interface HelpState {
  open: boolean
  /** null: the start page. */
  term: TermKey | null
  /** What had the focus before, to give it back. */
  from: HTMLElement | null
  focus: HelpFocus
  /** The panel closes because of a navigation, which takes care of the history itself. */
  navigating: boolean
  /**
   * The way from a hint to the panel. Without an opener a hint shows no "More in Help" link, so
   * the panel's host registers itself here.
   */
  opener: ((term: TermKey, from?: HTMLElement | null) => void) | null
}

export const useHelp = create<HelpState>(() => ({
  open: false,
  term: null,
  from: null,
  focus: 'back',
  navigating: false,
  opener: null,
}))

export function showHelp(term: TermKey | null = null, from?: HTMLElement | null) {
  const { open } = useHelp.getState()
  const active = document.activeElement
  useHelp.setState({
    open: true,
    term,
    focus: 'back',
    navigating: false,
    // Asked again while open: the way back stays the first one.
    ...(open ? {} : { from: from ?? (active instanceof HTMLElement ? active : null) }),
  })
}

export function closeHelp(focus: HelpFocus = 'back', navigating = false) {
  useHelp.setState({ open: false, focus, navigating })
}
