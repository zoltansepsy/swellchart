import { useUi } from '@/stores/ui'

/**
 * Opens the panel with the Context card, which is at its top. A panel that was open already may be
 * scrolled, so it is scrolled back; one that is opening must not be: it is still outside the frame,
 * and the browser would scroll the chart sideways to reach it.
 */
export function showContextCard() {
  const ui = useUi.getState()
  const open = ui.sidePanel === 'watchlist'
  ui.setSidePanel('watchlist')
  if (!open) return
  requestAnimationFrame(() =>
    document.querySelector('[data-context-card]')?.scrollIntoView?.({ block: 'nearest' }),
  )
}
