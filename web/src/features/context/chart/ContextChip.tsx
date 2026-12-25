import { CalendarClock } from 'lucide-react'

import { useReleaseNow } from '@/features/context/api'
import { dueReleases, nextPerEvent, RELEASE_SHORT, whenText } from '@/features/context/releases'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

const shape =
  'price inline-flex min-h-6 max-w-full items-center gap-1 self-start rounded-md border px-2 text-left text-xs'
const DAY = 24 * 60 * 60_000

/** Opens the panel with the Context card and scrolls to it: the panel may be open and scrolled. */
function showCard(layout: 'phone' | 'tablet') {
  if (layout === 'phone') useUi.getState().setMarketSheetOpen(true)
  else useUi.getState().setSidePanel('watchlist')
  requestAnimationFrame(() =>
    document.querySelector('[data-context-card]')?.scrollIntoView?.({ block: 'nearest' }),
  )
}

/**
 * In the chart's legend: the release that is close or comes within a day; else, that the calendar
 * may be out of date; else nothing.
 */
export function ContextChip() {
  const { data, now } = useReleaseNow()
  const layout = useUi((s) => s.layoutMode)
  if (!data) return null
  const [due] = dueReleases(data, now)
  const next = nextPerEvent(data, now)[0]
  const release = due ?? (next && Date.parse(next.ts) - now <= DAY ? next : undefined)
  if (!release && !data.sources.some((s) => s.out_of_date)) return null
  const text = release
    ? `${RELEASE_SHORT[release.event]} ${whenText(release, now)}`
    : 'Calendar may be out of date'
  const content = (
    <>
      <CalendarClock aria-hidden className={cn('size-3 shrink-0', due && 'text-warning')} />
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
