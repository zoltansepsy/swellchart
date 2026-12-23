import { StartDialog, type StartSummary } from '@/features/backtests/StartDialog'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

const summary: StartSummary = {
  values: {
    from: '2018-01-01',
    to: '2026-12-20',
    timeframes: ['1w', '1d', '4h', '1h'],
    equity: '10000',
  },
  start: '2018-01-01',
  end: '2026-12-21',
  seconds: 7260,
  cpuSeconds: 24_200,
  secondsWithout15m: null,
}

const meta = preview.meta({
  title: 'Backtests/Start dialog',
  component: StartDialog,
  args: { summary, open: true, onOpenChange: () => {} },
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
  decorators: [
    (Story) => (
      <Providers>
        <Story />
      </Providers>
    ),
  ],
})

export const Default = meta.story({})

export const With15m = meta.story({
  args: {
    summary: {
      ...summary,
      values: { ...summary.values, timeframes: ['1w', '1d', '4h', '1h', '15m'] },
      seconds: 46_260,
      cpuSeconds: 154_200,
      secondsWithout15m: 7260,
    },
  },
})
