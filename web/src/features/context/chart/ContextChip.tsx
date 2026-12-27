import { CalendarClock, Gauge } from 'lucide-react'

import { useContextWords } from '@/features/context/chart/useContextWords'
import type { Instrument } from '@/lib/market'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const shape =
  'price inline-flex min-h-6 max-w-full items-center gap-1 self-start rounded-md border px-2 text-left text-xs'

/**
 * Opens the panel with the Context card, which is at its top. A panel that was open already may be
 * scrolled, so it is scrolled back; one that is opening must not be: it is still outside the frame,
 * and the browser would scroll the chart sideways to reach it.
 */
function showCard(layout: 'phone' | 'tablet') {
  const ui = useUi.getState()
  const open = layout === 'phone' ? ui.marketSheetOpen : ui.sidePanel === 'watchlist'
  if (layout === 'phone') ui.setMarketSheetOpen(true)
  else ui.setSidePanel('watchlist')
  if (!open) return
  requestAnimationFrame(() =>
    document.querySelector('[data-context-card]')?.scrollIntoView?.({ block: 'nearest' }),
  )
}

/**
 * In the chart's legend: on a Bitcoin chart the market readings that are not normal; then the release that is close or
 * comes within a day, or else that the calendar may be out of date. Nothing when there is neither.
 */
export function ContextChip({ instrument }: { instrument: Instrument }) {
  const layout = useUi((s) => s.layoutMode)
  const { words, calendar, due, marked: markedWords } = useContextWords(instrument)
  const text = [...words, calendar].filter(Boolean).join(' · ')
  if (!text) return null
  const Icon = calendar ? CalendarClock : Gauge
  const marked = due || markedWords
  const content = (
    <>
      <Icon aria-hidden className={cn('size-3 shrink-0', marked && 'text-warning')} />
      {text}
    </>
  )
  // The desktop layout has the Context card in view beside the chart.
  if (layout === 'desktop') return <p className={shape}>{content}</p>
  return (
    <button
      type="button"
      aria-label={`${text}. Show the context card`}
      onClick={() => showCard(layout)}
      className={cn(
        shape,
        'hover:bg-accent/50 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
      )}
    >
      {content}
    </button>
  )
}
