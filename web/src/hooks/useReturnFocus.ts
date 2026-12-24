import { useCallback, useLayoutEffect, useRef, type RefObject } from 'react'

/**
 * Surfaces that open from store state have no Radix trigger, so Radix cannot give focus back when
 * they close. This remembers the element that had focus when `open` became true (a layout effect
 * runs before Radix moves focus into the surface) and returns the handler for `onCloseAutoFocus`
 * that focuses it again.
 */
export function useReturnFocus(open: boolean, fallback?: string): (event: Event) => void {
  const opener = useRef<HTMLElement | null>(null)
  useLayoutEffect(() => {
    const active = document.activeElement
    if (open && active instanceof HTMLElement && active !== document.body) opener.current = active
  }, [open])
  return useCallback(
    (event: Event) => {
      event.preventDefault()
      // If the opener is gone (a list item that was removed), land on `fallback` when it is there (a
      // surface still open underneath), else on the main content, not <body>.
      const target = opener.current?.isConnected
        ? opener.current
        : (fallback && document.querySelector<HTMLElement>(fallback)) ||
          document.getElementById('main')
      target?.focus()
    },
    [fallback],
  )
}

/**
 * For panels that are not modal (inspector, side panel, drawer): when one closes while focus is in
 * it (or lost), focus moves to the button that toggles it, so the next Tab continues from there.
 */
export function useFocusToggleOnClose(
  open: boolean,
  toggleSelector: string,
  panel: RefObject<HTMLElement | null>,
) {
  const wasOpen = useRef(open)
  useLayoutEffect(() => {
    if (wasOpen.current && !open) {
      const active = document.activeElement
      if (!active || active === document.body || panel.current?.contains(active)) {
        document.querySelector<HTMLElement>(toggleSelector)?.focus()
      }
    }
    wasOpen.current = open
  }, [open, toggleSelector, panel])
}

/** Like useFocusToggleOnClose, but first tries the element that had focus when the panel opened. */
export function useOpenerOrToggleOnClose(
  open: boolean,
  toggleSelector: string,
  panel: RefObject<HTMLElement | null>,
) {
  const opener = useRef<HTMLElement | null>(null)
  const wasOpen = useRef(false)
  useLayoutEffect(() => {
    const active = document.activeElement
    if (open && !wasOpen.current) {
      const outside = active !== document.body && !panel.current?.contains(active)
      opener.current = active instanceof HTMLElement && outside ? active : null
    } else if (!open && wasOpen.current) {
      if (!active || active === document.body || panel.current?.contains(active)) {
        const target = opener.current?.isConnected
          ? opener.current
          : document.querySelector<HTMLElement>(toggleSelector)
        target?.focus()
      }
    }
    wasOpen.current = open
  }, [open, toggleSelector, panel])
}
