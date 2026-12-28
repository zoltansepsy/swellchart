import { useEffect, type RefObject } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'

/** Keys that move the chart, and so the mark from under its card. */
const MOVING = new Set(['ArrowLeft', 'ArrowRight', 'Home', 'End', '+', '-', '=', '_'])

/**
 * Closes a card pinned over the chart: Escape, a press outside, a key that moves the chart, or the
 * focus going to something else in the chart, so that two cards never lie on each other.
 */
export function useCardClose(
  holder: RefObject<HTMLDivElement | null>,
  open: boolean,
  close: () => void,
) {
  const { chart } = useChart()
  useEffect(() => {
    if (!open) return
    const frame = holder.current!.parentElement!
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as Node
      // Not the keys of a dialog that is open over the chart.
      if (target !== document.body && !frame.contains(target)) return
      if (e.key === 'Escape') {
        // The card only: not the selection behind it.
        e.stopPropagation()
        close()
      } else if (target === frame && MOVING.has(e.key)) close()
    }
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node
      // Presses on the chart itself are the click target's.
      if (holder.current?.contains(target) || chart.chartElement().contains(target)) return
      close()
    }
    const onFocus = (e: FocusEvent) => {
      const target = e.target as Node
      // Not the chart itself: the card stays while its keys are used there.
      if (target === frame || target === chart.chartElement()) return
      if (frame.contains(target) && !holder.current?.contains(target)) close()
    }
    document.addEventListener('focusin', onFocus, true)
    document.addEventListener('keydown', onKey, true)
    document.addEventListener('pointerdown', onDown, true)
    return () => {
      document.removeEventListener('focusin', onFocus, true)
      document.removeEventListener('keydown', onKey, true)
      document.removeEventListener('pointerdown', onDown, true)
    }
  }, [open, close, chart, holder])
}
