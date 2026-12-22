import { ConflictChip } from '@/features/mtf/ConflictChip'
import { resetStores } from '@/test/fixtures'
import { MTF_INSTRUMENT, seedMtf } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const meta = preview.meta({
  title: 'Chart/Conflict chip',
  component: ConflictChip,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useUi.setState({ instrument: MTF_INSTRUMENT, timeframe: '1h', layoutMode: 'tablet' })
  },
})

/** 1h is in conflict with 4h: click the chip to read why. */
export const Default = meta.story({
  render: () => (
    <Providers seed={(client) => seedMtf(client, { timeframe: null, conflicts: 1 })}>
      <div className="flex h-dvh items-start bg-background p-4">
        <ConflictChip instrument={MTF_INSTRUMENT} timeframe="1h" />
      </div>
    </Providers>
  ),
})
