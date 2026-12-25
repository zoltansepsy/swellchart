import { Newspaper } from 'lucide-react'
import { Link } from 'react-router'

import { DETAIL_VIEWS } from '@/app/shell/detailViews'
import { MarketPanel } from '@/app/shell/MarketPanel'
import { SelectionDetails } from '@/app/shell/SelectionDetails'
import { BottomSheet } from '@/components/BottomSheet'
import { Button } from '@/components/ui/button'
import { useUi } from '@/stores/ui'

/** Phone: the selected item's details in a draggable bottom sheet. */
export function DetailSheet() {
  const open = useUi((s) => s.detailSheetOpen)
  const selection = useUi((s) => s.selection)
  const setOpen = useUi((s) => s.setDetailSheetOpen)
  const title = selection ? DETAIL_VIEWS[selection.kind].title : 'Details'
  return (
    <BottomSheet open={open && selection !== null} onOpenChange={setOpen} title={title}>
      <SelectionDetails />
    </BottomSheet>
  )
}

/** Phone: instrument, timeframe and overlays in a bottom sheet. */
export function MarketSheet() {
  const open = useUi((s) => s.marketSheetOpen)
  const setOpen = useUi((s) => s.setMarketSheetOpen)
  return (
    <BottomSheet open={open} onOpenChange={setOpen} title="Market" snapPoints={[0.7]}>
      {/* Above the panel: below the watchlist and the toggles nobody would find it. */}
      <div className="border-b px-2 pb-1">
        <Button variant="ghost" size="sm" asChild className="w-full justify-start">
          <Link to="/news" onClick={() => setOpen(false)}>
            <Newspaper aria-hidden />
            News
          </Link>
        </Button>
      </div>
      <MarketPanel onSelectInstrument={() => setOpen(false)} />
    </BottomSheet>
  )
}
