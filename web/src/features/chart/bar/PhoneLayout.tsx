/** The phone's chart screen: rows above and below the chart. Nothing lies over it. */
import { useState, type ReactNode } from 'react'

import { FactsSkeleton } from '@/features/chart/bar/PhoneFacts'
import { PHONE_ROWS, type PhoneRow, type PhoneSlots } from '@/features/chart/bar/rows'
import { TimeframeSwiper } from '@/features/mtf/TimeframeSwiper'
import { cn } from '@/lib/utils'

export function PhoneLayout({
  instrument,
  landscape = false,
  chart,
  footer,
}: {
  instrument: string
  /** A turned phone: the chart alone, plus one line. */
  landscape?: boolean
  /** The chart, given the places its rows go to. */
  chart: (slots: PhoneSlots) => ReactNode
  /** Under the rows, such as the replay bar. */
  footer?: ReactNode
}) {
  const [slots, setSlots] = useState<PhoneSlots>({})
  // One callback per row, so that React does not attach it again on every render.
  const [attach] = useState(() =>
    Object.fromEntries(
      (['line', ...PHONE_ROWS.above, ...PHONE_ROWS.below] as const).map((name) => [
        name,
        (el: HTMLDivElement | null) => setSlots((s) => ({ ...s, [name]: el })),
      ]),
    ),
  )
  const row = (name: PhoneRow) =>
    name === 'lengths' ? (
      <TimeframeSwiper key={name} instrument={instrument} />
    ) : (
      <div key={name} ref={attach[name]} className="shrink-0 empty:hidden">
        {(name === 'facts' || name === 'line') && !slots[name] && <FactsSkeleton />}
      </div>
    )
  return (
    <div className="flex size-full flex-col">
      {/* Large text: the rows grow, the chart keeps its height and this part scrolls. */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        {landscape ? [row('line'), row('view')] : PHONE_ROWS.above.map(row)}
        <div className={cn('relative flex-1', landscape ? 'min-h-0' : 'min-h-[220px]')}>
          {chart(slots)}
        </div>
        {!landscape && PHONE_ROWS.below.map(row)}
      </div>
      {/* The replay bar stays in reach. */}
      {footer}
    </div>
  )
}
