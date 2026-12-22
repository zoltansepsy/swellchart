import { useSummaryLine } from '@/features/chart/overlays/hooks'

/** Overlay (renders nothing): adds the cell's sentence to the chart's screen-reader summary. */
export function CellSummaryLine({ text }: { text: string | null }) {
  useSummaryLine('mtf', text)
  return null
}
