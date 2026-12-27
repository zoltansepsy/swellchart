import { useSyncExternalStore } from 'react'

import { useLayout } from '@/app/layout'
import { BottomSheet } from '@/components/BottomSheet'
import { Said } from '@/components/Said'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import type { MarkAt } from '@/features/chart/overlays/ChartMarks'
import { useChart } from '@/features/chart/overlays/hooks'
import { MARK_GROUPS, type MarkSource } from '@/features/chart/overlays/marks'
import { formatPct, formatPrice } from '@/lib/format'

const TITLE = 'What is on the chart now'

interface Props {
  sources: ReadonlyMap<string, MarkSource>
  onClose: () => void
  /** The entry that takes the keyboard when the list opens: the one come back to. */
  focus?: string | undefined
  /** Shows the chosen mark's card; null: its layer shows its own. */
  onChoose: (at: MarkAt | null) => void
}

/**
 * Every mark on the chart with its name, value and distance from the price, the highest first
 * within each group: the keyboard's and the screen reader's way to what a mouse can point at.
 */
export default function ChartList({ sources, focus, onClose, onChoose }: Props) {
  const { controller, chart, decimals } = useChart()
  const phone = useLayout().mode === 'phone'
  const last = controller.lastClose
  const dropped = useSyncExternalStore(
    controller.labels.subscribe,
    () => controller.labels.droppedLabels,
  )
  const unnamed = new Set(dropped.map((label) => label.id))

  const groups = MARK_GROUPS.map((group) => {
    const seen = new Set<string>()
    const rows = [...sources.values()]
      .filter((source) => source.group === group)
      .flatMap((source) =>
        source.list().flatMap((mark) => {
          const card = source.card(mark.id)
          if (!card || seen.has(mark.id)) return []
          seen.add(mark.id)
          return [{ ...mark, name: card.name, source }]
        }),
      )
      .sort((a, b) => (b.price ?? -Infinity) - (a.price ?? -Infinity))
    return { group, rows }
  }).filter((g) => g.rows.length > 0)

  const choose = (row: (typeof groups)[number]['rows'][number]) => {
    // On a phone the card comes first; its "Details" selects.
    if (!phone || row.source.ownCard) row.source.select?.(row.id)
    if (row.source.ownCard) return onChoose(null)
    const { width, height } = chart.paneSize(0)
    const y = row.price === null ? null : controller.candles.priceToCoordinate(row.price)
    onChoose({ id: row.id, x: width / 2, y: Math.max(0, Math.min(height, y ?? height / 2)) })
  }

  const list = (
    <div className="flex flex-col gap-3 px-4 pt-2 pb-4">
      {groups.length === 0 && <p className="text-sm">Nothing is marked on the chart.</p>}
      {groups.map(({ group, rows }) => (
        <section key={group} aria-label={group}>
          <h3 className="text-xs font-medium text-muted-foreground">{group}</h3>
          <ul>
            {rows.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  // After the dialog has taken the focus for itself.
                  ref={
                    row.id === focus
                      ? (entry) => void window.setTimeout(() => entry?.focus())
                      : undefined
                  }
                  className="flex min-h-10 w-full flex-col justify-center rounded-md px-2 py-1 text-left outline-none hover:bg-accent focus-visible:ring-3 focus-visible:ring-ring/50"
                  onClick={() => choose(row)}
                >
                  <span className="text-sm">
                    <Said>{row.name}</Said>
                  </span>
                  {unnamed.has(row.id) && (
                    <span className="text-xs text-muted-foreground">No room on the chart</span>
                  )}
                  {row.price !== null && (
                    <span className="price text-xs text-muted-foreground">
                      <Said>
                        {`Level ${row.approximate ? '≈ ' : ''}${formatPrice(row.price, decimals)}${
                          last
                            ? ` · ${formatPct(Math.abs(row.price / last - 1) * 100, 1).replace(/^\+/, '')} ${
                                row.price >= last ? 'above' : 'below'
                              } the price`
                            : ''
                        }`}
                      </Said>
                    </span>
                  )}
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )

  if (phone) {
    return (
      <BottomSheet open onOpenChange={(open) => !open && onClose()} title={TITLE}>
        {list}
      </BottomSheet>
    )
  }
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent aria-describedby={undefined} className="max-h-[80vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{TITLE}</DialogTitle>
        </DialogHeader>
        {list}
      </DialogContent>
    </Dialog>
  )
}
