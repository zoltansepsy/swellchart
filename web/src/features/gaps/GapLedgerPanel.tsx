import { Link } from 'react-router'

import { Button } from '@/components/ui/button'
import { GapLedger } from '@/features/gaps/ledger/GapLedger'

/** The bottom drawer's Gaps tab: the compact CME ledger and the way to the full screen. */
export function GapLedgerPanel() {
  return (
    <div className="flex flex-col">
      <div className="flex justify-end gap-1 px-2 pt-2">
        <Button asChild variant="ghost" size="sm">
          <Link to="/gaps">Open the Gaps screen</Link>
        </Button>
        <Button asChild variant="ghost" size="sm">
          <Link to="/gaps?tab=stats">How often they fill</Link>
        </Button>
      </div>
      <GapLedger variant="drawer" />
    </div>
  )
}
