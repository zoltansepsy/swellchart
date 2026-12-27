import { RiskRuler } from '@/features/plans/RiskRuler'
import type { Plan } from '@/lib/plans'
import { fixturePlan, fixtureShortPlan, fixtureThrustPlan, pair } from '@/test/planFixtures'
import preview from '../../../.storybook/preview'

const long = fixturePlan()
const stopAt = (price: number): Plan => ({
  ...long,
  entry: { ...long.entry, zone: null },
  stop: { ...long.stop, price: pair(price) },
})
const liqAt = (price: number): Plan => ({
  ...long,
  sizing: { ...long.sizing, liquidation_price: price },
})
const close: Plan = {
  ...long,
  targets: long.targets.map((t, i) => ({
    ...t,
    zone: [101_200 + i * 250, 101_300 + i * 250] as [number, number],
  })),
}

const CASES: [string, Plan][] = [
  ['Long', long],
  ['Short', fixtureShortPlan()],
  ['Tight stop, 0.2%', stopAt(96_980 * 0.998)],
  ['Liquidation very near', liqAt(94_700)],
  ['Liquidation very far', liqAt(9_000)],
  ['Thrust, one target', fixtureThrustPlan()],
  ['Three targets close together', close],
]

/** The widths of a ruler: the narrowest, two phones and a card of the Plans screen. */
const WIDTHS = [280, 328, 358, 702]

const meta = preview.meta({ title: 'Plans/Risk ruler', component: RiskRuler })

export const Gallery = meta.story({
  args: { plan: long, decimals: 1 },
  render: () => (
    <div className="flex flex-col gap-2 p-3">
      {CASES.map(([name, plan]) => (
        <section key={name} className="flex flex-col gap-1">
          <h2 className="text-sm font-medium">{name}</h2>
          <div className="flex flex-wrap items-start gap-2">
            {WIDTHS.map((width) => (
              // The border adds 2 px: the ruler is `width` wide.
              <div key={width} className="box-content border bg-card px-1" style={{ width }}>
                <RiskRuler plan={plan} decimals={1} />
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  ),
})

/** A triangle thrust: the entry moves, the target is a single price. */
export const Moving = meta.story({
  args: { plan: fixtureThrustPlan(), decimals: 1 },
  render: (args) => (
    <div className="flex flex-wrap gap-4 p-4">
      {[320, 640].map((width) => (
        <div key={width} className="rounded-lg border bg-card p-3" style={{ width }}>
          <RiskRuler {...args} />
        </div>
      ))}
    </div>
  ),
})
