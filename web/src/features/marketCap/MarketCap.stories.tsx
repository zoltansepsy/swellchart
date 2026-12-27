import { MarketCapScreen } from '@/features/marketCap/MarketCapScreen'
import { capKey, type MarketCap } from '@/features/marketCap/api'
import { capData, capPeriods } from '@/test/marketCapFixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../.storybook/preview'

const meta = preview.meta({ title: 'Market cap/Screen', parameters: { layout: 'fullscreen' } })

const screen = (data: MarketCap) => (
  <Providers path="/market-cap" seed={(c) => c.setQueryData(capKey('1d'), data)}>
    <div className="h-dvh bg-background text-foreground">
      <MarketCapScreen />
    </div>
  </Providers>
)

export const Default = meta.story({ render: () => screen(capData()) })
export const NotUpdating = meta.story({
  render: () =>
    screen(
      capData({
        state: 'not_updating',
        not_updating_since: '2027-01-10T08:00:00Z',
        periods: capPeriods(30).filter((_, i) => i < 12 || i > 15),
      }),
    ),
})
export const NoSamples = meta.story({
  render: () => screen(capData({ state: 'waiting', periods: [], collected_since: null })),
})
