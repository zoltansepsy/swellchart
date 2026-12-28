import { useLocation } from 'react-router'

import { MarketPanel } from '@/app/shell/MarketPanel'

/** Desktop: the narrow docked rail with the market controls. */
export function LeftRail() {
  const onChart = useLocation().pathname === '/chart'
  return (
    <aside aria-label="Market" className="relative w-56 shrink-0 overflow-y-auto border-r bg-card">
      {/* The chart has its candle lengths in the row above it. */}
      <MarketPanel showTimeframes={!onChart} />
    </aside>
  )
}
