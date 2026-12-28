import { useLayoutEffect, useState, type RefObject } from 'react'

import { PANEL } from '@/lib/panels'
import { useUi } from '@/stores/ui'

/** A screen narrower than a small phone beside a panel is left under it. */
export const LEAST_WIDTH = 360

/** How many pixels of a screen a panel of this width, at the right edge of `main`, covers. */
export function coveredWidth(screen: { left: number; right: number }, edge: number, panel: number) {
  if (panel <= 0) return 0
  const covered = Math.max(0, Math.round(screen.right - (edge - panel)))
  return screen.right - screen.left - covered < LEAST_WIDTH ? 0 : covered
}

/** The width in rem of the panel open over the right edge. */
export function usePanelRem(): number {
  return useUi((s) => {
    if (s.layoutMode === 'phone') return 0
    if (s.copilotOpen)
      return PANEL[s.layoutMode === 'desktop' ? 'copilotDesktop' : 'copilotTablet'].rem
    const details = s.layoutMode === 'desktop' ? s.inspectorOpen : s.sidePanel !== 'closed'
    return details ? PANEL.side.rem : 0
  })
}

/**
 * The pixels of this element that an open panel covers. Panels slide over the screen; the chart
 * screen draws that much narrower, so that its rows, price axis and names stay beside them.
 */
export function useCoveredRight(ref: RefObject<HTMLElement | null>): number {
  const rem = usePanelRem()
  const [covered, setCovered] = useState(0)
  useLayoutEffect(() => {
    const element = ref.current
    const main = element?.closest('main')
    if (rem === 0 || !element || !main) return
    const measure = () => {
      const panel = rem * parseFloat(getComputedStyle(document.documentElement).fontSize || '16')
      setCovered(
        coveredWidth(element.getBoundingClientRect(), main.getBoundingClientRect().right, panel),
      )
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    observer.observe(main)
    return () => observer.disconnect()
  }, [ref, rem])
  return rem === 0 ? 0 : covered
}
