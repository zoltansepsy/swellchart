import { AppShell } from '@/app/AppShell'
import { ChartSkeleton } from '@/components/Skeletons'
import { PlansScreen } from '@/features/plans/PlansScreen'
import { resetStores } from '@/test/fixtures'
import { seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

/**
 * For `visual/turned-phone.spec.ts`, no screenshots. The real `AppShell`, which reads the window
 * itself (the `Shell/Layout` stories are handed a layout), and a stand-in for the chart, because
 * the real one opens exchange streams.
 */
const meta = preview.meta({
  title: 'Shell/Turned phone',
  component: AppShell,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useUi.setState({ instrument: 'BTCUSDT@binance-spot' })
  },
})

export const Plans = meta.story({
  render: () => (
    <Providers
      path="/plans"
      seed={seedPlanQueries}
      screens={[
        { path: 'chart', element: <ChartSkeleton /> },
        { path: 'plans', element: <PlansScreen /> },
      ]}
    >
      <AppShell />
    </Providers>
  ),
})
