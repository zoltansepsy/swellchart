import type { CellCounts } from '@/features/mtf/summary'
import type { Timeframe } from '@/lib/contract'

/** The cell's sentence for screen readers: "4h: top count expects down. Conflicts with 1h." */
export function cellSentence(tf: Timeframe, counts: CellCounts | null): string {
  if (counts === null) return `${tf}: not analysed.`
  const top = counts.shown.find((s) => s.rank === 1)
  const move = counts.nextMove
  const parts = [top && move ? `${tf}: top count expects ${move}.` : `${tf}: no counts stored.`]
  const partners = [
    ...new Set(
      counts.conflicts.map((c) =>
        c.higher_timeframe === tf ? c.lower_timeframe : c.higher_timeframe,
      ),
    ),
  ]
  if (partners.length > 0) parts.push(`Conflicts with ${partners.join(' and ')}.`)
  if (!counts.inTree) parts.push('Not in the highlighted tree.')
  return parts.join(' ')
}
