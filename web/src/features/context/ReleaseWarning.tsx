import { CalendarClock } from 'lucide-react'

import { useReleaseNow } from '@/features/context/api'
import { dueReleases, warningText } from '@/features/context/releases'

/** A line for each release that is close; nothing outside the window or without the calendar. */
export function ReleaseWarning() {
  const { data, now } = useReleaseNow()
  if (!data) return null
  return dueReleases(data, now).map((r) => (
    <p key={`${r.event}:${r.ts}`} className="flex items-start gap-1.5 text-xs">
      <CalendarClock aria-hidden className="mt-0.5 size-3.5 shrink-0 text-warning" />
      {warningText(r, now)}
    </p>
  ))
}
