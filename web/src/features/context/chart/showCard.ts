import { useUi } from '@/stores/ui'

/**
 * Opens the panel with the Context card, which is at its top. A panel that was open already may be
 * scrolled, so it is scrolled back; one that is opening must not be: it is still outside the frame,
 * and the browser would scroll the chart sideways to reach it.
 */
export function showContextCard(layout: 'phone' | 'tablet') {
  const ui = useUi.getState()
  const open = layout === 'phone' ? ui.marketSheetOpen : ui.sidePanel === 'watchlist'
  if (layout === 'phone') ui.setMarketSheetOpen(true)
  else ui.setSidePanel('watchlist')
  if (!open) return
  requestAnimationFrame(() =>
    document.querySelector('[data-context-card]')?.scrollIntoView?.({ block: 'nearest' }),
  )
}
