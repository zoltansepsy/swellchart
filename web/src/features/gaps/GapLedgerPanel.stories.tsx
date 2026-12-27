import { GapLedgerPanel } from '@/features/gaps/GapLedgerPanel'
import { useLedger } from '@/features/gaps/ledger/store'
import { resetStores } from '@/test/fixtures'
import { seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

const meta = preview.meta({
  title: 'Gaps/Drawer',
  component: GapLedgerPanel,
  tags: ['desktop-only'],
  beforeEach: () => {
    resetStores()
    useLedger.setState(useLedger.getInitialState(), true)
  },
})

/** The drawer's Gaps tab at its desktop size (the drawer is 1216 px wide and 288 px tall). */
export const Default = meta.story({
  render: () => (
    <Providers seed={(c) => seedGapQueries(c)}>
      <div className="h-72 w-[1216px] overflow-auto border bg-card">
        <GapLedgerPanel />
      </div>
    </Providers>
  ),
})
