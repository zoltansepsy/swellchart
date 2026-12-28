/** The chart screen of a tablet and a desktop: rows above the chart. Nothing lies over them. */
import { useRef, useState, type ReactNode } from 'react'

import type { DesktopRow, DesktopSlots } from '@/features/chart/bar/rows'
import { useBannerInset } from '@/features/chart/useBannerInset'
import { useCoveredRight } from '@/features/chart/useCoveredRight'

/** Each row keeps its room from the start, so that the chart does not jump as they fill. */
const ROOM: Record<DesktopRow, string> = {
  market: 'min-h-11 border-b',
  counts: 'min-h-11 border-b',
  facts: 'min-h-10 border-b',
  view: '',
}

export function DesktopLayout({
  grid = false,
  chart,
  footer,
}: {
  /** The grid's own rows: the market's and the warnings, over the four charts. */
  grid?: boolean
  /** The chart, given the places its rows go to. */
  chart: (slots: DesktopSlots) => ReactNode
  /** Under the chart, such as the replay bar. */
  footer?: ReactNode
}) {
  const [slots, setSlots] = useState<DesktopSlots>({})
  const names: readonly DesktopRow[] = grid
    ? ['market', 'facts']
    : ['market', 'counts', 'facts', 'view']
  // One callback per row, so that React does not attach it again on every render.
  const [attach] = useState(() =>
    Object.fromEntries(
      (['market', 'counts', 'facts', 'view'] as const).map((name) => [
        name,
        (el: HTMLDivElement | null) => setSlots((s) => ({ ...s, [name]: el })),
      ]),
    ),
  )
  // The shell's banner about old data stands over the top of the screen: the rows start under it.
  const inset = useBannerInset()
  const screen = useRef<HTMLDivElement>(null)
  const covered = useCoveredRight(screen)
  return (
    // Beside an open panel the screen is drawn narrower: rows, price axis and names stay in view.
    <div ref={screen} className="flex size-full flex-col" style={{ paddingRight: covered }}>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto" style={{ paddingTop: inset }}>
        {names.map((name) => (
          <div
            key={name}
            ref={attach[name]}
            data-row={name}
            className={`shrink-0 ${grid && name === 'facts' ? 'border-b empty:hidden' : ROOM[name]}`}
          />
        ))}
        <div className="relative min-h-[240px] flex-1">{chart(slots)}</div>
      </div>
      {footer}
    </div>
  )
}
