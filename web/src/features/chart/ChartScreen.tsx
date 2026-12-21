import { CandlestickChart } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { PriceChart } from '@/features/chart/PriceChart'
import { useUi } from '@/stores/ui'

export function ChartScreen() {
  const timeframe = useUi((s) => s.timeframe)

  return (
    <div className="relative size-full">
      <PriceChart candles={[]} label={`BTC price chart, ${timeframe}. No data loaded yet.`} />
      <div className="pointer-events-none absolute inset-0">
        <EmptyState icon={CandlestickChart} title="No candles yet">
          Candles arrive with M1 Data; gaps, FVGs and pivots are drawn on this chart from M3.
        </EmptyState>
      </div>
    </div>
  )
}
