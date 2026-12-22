import { ChartView } from '@/features/chart/ChartView'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import type { Instrument } from '@/lib/market'
import type { Plan } from '@/lib/plans'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { planFromBars, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../../.storybook/preview'

const SPOT = instruments[0]!
const PERP = instruments[1]!
const hourly = fixtureBars({ count: 300, tf: '1h', volatility: 0.004 })
const long = planFromBars(hourly, '1h')

/** The long plan mirrored about its entry: a short on the same bars. */
function mirrored(plan: Plan): Plan {
  const about = plan.entry.price.perp
  const flip = (n: number) => Math.round((2 * about - n) * 100) / 100
  const pair = (p: { perp: number; spot: number }) => ({
    perp: flip(p.perp),
    spot: flip(p.perp) - plan.basis,
  })
  return {
    ...plan,
    side: 'short',
    entry: {
      ...plan.entry,
      zone: plan.entry.zone && [pair(plan.entry.zone[0]), pair(plan.entry.zone[1])],
    },
    stop: { ...plan.stop, price: pair(plan.stop.price) },
    targets: plan.targets.map((t) => {
      const [a, b] = t.zone
      return {
        ...t,
        zone: [flip(b), flip(a)],
        zone_spot: [flip(b) - plan.basis, flip(a) - plan.basis],
      }
    }),
    sizing: { ...plan.sizing, liquidation_price: flip(plan.sizing.liquidation_price) },
  }
}

function Story({ instrument, plan }: { instrument: Instrument; plan: Plan }) {
  return (
    <Providers seed={(c) => seedPlanQueries(c, { plans: [plan] })}>
      <ChartStory
        instrument={instrument}
        timeframe="1h"
        candles={candlesState(hourly)}
        overlays={<PlanLayer instrument={instrument} />}
      />
    </Providers>
  )
}

function select(instrument: Instrument) {
  return () => {
    resetStores()
    useUi.setState({
      instrument: instrument.key,
      timeframe: '1h',
      selection: { kind: 'plan', id: String(long.id) },
    })
  }
}

const meta = preview.meta({
  title: 'Chart/Plans',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
})

/** A selected long on its perpetual. */
export const Perp = meta.story({
  beforeEach: select(PERP),
  render: () => <Story instrument={PERP} plan={long} />,
})

/** On the analysed series: the spot equivalents, marked ≈. */
export const Spot = meta.story({
  beforeEach: select(SPOT),
  render: () => <Story instrument={SPOT} plan={long} />,
})

export const Short = meta.story({
  beforeEach: select(PERP),
  render: () => <Story instrument={PERP} plan={mirrored(long)} />,
})
