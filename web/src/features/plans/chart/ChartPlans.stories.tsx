import { ChartView } from '@/features/chart/ChartView'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import type { Instrument } from '@/lib/market'
import type { Plan } from '@/lib/plans'
import { ChartStory } from '@/test/ChartHarness'
import { candlesState, fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { resample } from '@/test/mtfFixtures'
import { planFromBars, seedPlanQueries, thrustPlanFromBars } from '@/test/planFixtures'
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

const fourHourly = resample(hourly, '4h')
const iso = (seconds: number) => new Date(seconds * 1000).toISOString()
/** A 1h plan made and dismissed partway through 4h bars. */
const dismissed: Plan = {
  ...long,
  status: 'dismissed',
  as_of: iso(fourHourly.at(-30)!.time + 3600),
  status_changed_at: iso(fourHourly.at(-12)!.time + 2 * 3600),
}

function Story({
  instrument,
  plan,
  timeframe = '1h',
}: {
  instrument: Instrument
  plan: Plan
  timeframe?: '1h' | '4h'
}) {
  return (
    <Providers seed={(c) => seedPlanQueries(c, { plans: [plan] })}>
      <ChartStory
        instrument={instrument}
        timeframe={timeframe}
        candles={candlesState(timeframe === '1h' ? hourly : fourHourly)}
        overlays={<PlanLayer instrument={instrument} />}
      />
    </Providers>
  )
}

const thrust = thrustPlanFromBars(hourly, '1h')
const thrustShort = thrustPlanFromBars(hourly, '1h', 'short')
const thrustArmed: Plan = {
  ...thrust,
  status: 'armed',
  // Reached twelve bars before the newest: the line holds that bar's level from there.
  armed_at: thrust.entry.line!.levels[18]!.at,
  status_changed_at: thrust.entry.line!.levels[18]!.at,
  entry: {
    ...thrust.entry,
    price: thrust.entry.line!.levels[17]!.price,
    line: { ...thrust.entry.line!, at: thrust.entry.line!.levels[17]!.at },
  },
}

function select(instrument: Instrument, plan: Plan = long, timeframe: '1h' | '4h' = '1h') {
  return () => {
    resetStores()
    useUi.setState({
      instrument: instrument.key,
      timeframe,
      selection: { kind: 'plan', id: String(plan.id) },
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

/** A triangle thrust: the entry follows the B–D line, joined to B and D by a dashed guide. */
export const Thrust = meta.story({
  beforeEach: select(PERP, thrust),
  render: () => <Story instrument={PERP} plan={thrust} />,
})

export const ThrustSpot = meta.story({
  beforeEach: select(SPOT, thrust),
  render: () => <Story instrument={SPOT} plan={thrust} />,
})

export const ThrustShort = meta.story({
  beforeEach: select(PERP, thrustShort),
  render: () => <Story instrument={PERP} plan={thrustShort} />,
})

/** Armed: the line is level from the bar that reached it. */
export const ThrustArmed = meta.story({
  beforeEach: select(PERP, thrustArmed),
  render: () => <Story instrument={PERP} plan={thrustArmed} />,
})

/** On a higher timeframe: the plan starts and ends between two bars, not at the left edge. */
export const DismissedOnFourHours = meta.story({
  beforeEach: select(PERP, dismissed, '4h'),
  render: () => <Story instrument={PERP} plan={dismissed} timeframe="4h" />,
})
