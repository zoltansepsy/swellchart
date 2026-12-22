import { TimeframeSwiper } from '@/features/mtf/TimeframeSwiper'
import { resetStores } from '@/test/fixtures'
import { MTF_INSTRUMENT, seedMtf } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const meta = preview.meta({
  title: 'Chart/Timeframe strip',
  component: TimeframeSwiper,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useUi.setState({ instrument: MTF_INSTRUMENT, timeframe: '1h', layoutMode: 'phone' })
  },
})

/** The phone's strip: five timeframes, a dot where a timeframe has a conflict. */
export const Default = meta.story({
  render: () => (
    <Providers seed={(client) => seedMtf(client, { timeframe: null, conflicts: 3 })}>
      <div className="w-[390px] bg-background">
        <TimeframeSwiper instrument={MTF_INSTRUMENT} />
      </div>
    </Providers>
  ),
})
