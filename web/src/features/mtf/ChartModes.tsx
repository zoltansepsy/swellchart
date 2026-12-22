import { MultiTimeframeGrid } from '@/features/mtf/MultiTimeframeGrid'
import { ReplaySingleChart } from '@/features/mtf/replay/ReplaySingleChart'
import type { Instrument } from '@/lib/market'

/** The chart screen's other modes, loaded on demand: the 2 × 2 grid, and replay of one chart. */
export default function ChartModes({
  instrument,
  grid,
}: {
  instrument: Instrument
  grid: boolean
}) {
  return grid ? (
    <MultiTimeframeGrid instrument={instrument} />
  ) : (
    <ReplaySingleChart instrument={instrument} />
  )
}
