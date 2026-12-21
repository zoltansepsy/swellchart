import { MarketPanel } from '@/app/shell/MarketPanel'

/** Desktop: the narrow docked rail with the market controls. */
export function LeftRail() {
  return (
    <aside aria-label="Market" className="w-56 shrink-0 overflow-y-auto border-r bg-card">
      <MarketPanel />
    </aside>
  )
}
