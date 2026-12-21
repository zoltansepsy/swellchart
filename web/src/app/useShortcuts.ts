import { useEffect } from 'react'

import { TIMEFRAMES, useUi } from '@/stores/ui'

function isTyping(target: EventTarget | null): boolean {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName))
  )
}

/**
 * Keyboard shortcuts (spec: Interaction): 1 to 5 switch timeframe, G toggles gaps, F toggles
 * FVGs. [ and ] cycle scenarios once scenarios exist (M4).
 */
export function useShortcuts() {
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey || isTyping(event.target)) return
      const ui = useUi.getState()
      const index = Number(event.key) - 1
      const timeframe = TIMEFRAMES[index]
      if (timeframe) ui.setTimeframe(timeframe)
      else if (event.key.toLowerCase() === 'g') ui.toggleGaps()
      else if (event.key.toLowerCase() === 'f') ui.toggleFvgs()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
}
