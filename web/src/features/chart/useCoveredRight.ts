import { useLayoutEffect, useState, type RefObject } from 'react'

import { useUi } from '@/stores/ui'

/** A chart narrower than this beside a panel is left under it: nothing could be read in it. */
export const LEAST_WIDTH = 240

/** How many pixels of a chart a panel of this width, at the right edge of the screen, covers. */
export function coveredWidth(chart: { left: number; right: number }, edge: number, panel: number) {
  if (panel <= 0) return 0
  const covered = Math.max(0, Math.round(chart.right - (edge - panel)))
  return chart.right - chart.left - covered < LEAST_WIDTH ? 0 : covered
}

/** The width in rem of the panel open over the right edge: the widths the shell gives them. */
function usePanelRem(): number {
  return useUi((s) => {
    if (s.layoutMode === 'phone') return 0
    if (s.copilotOpen) return s.layoutMode === 'desktop' ? 28 : 24
    const details = s.layoutMode === 'desktop' ? s.inspectorOpen : s.sidePanel !== 'closed'
    return details ? 20 : 0
  })
}

/**
 * The pixels of this element that an open panel covers. Panels slide over the chart; the chart is
 * drawn that much narrower, so that its price axis, its boxes and its names stay beside them.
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
