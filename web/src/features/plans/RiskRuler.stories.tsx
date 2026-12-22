import { RiskRuler } from '@/features/plans/RiskRuler'
import type { Plan } from '@/lib/plans'
import { fixturePlan, fixtureShortPlan, fixtureThrustPlan, pair } from '@/test/planFixtures'
import preview from '../../../.storybook/preview'

const long = fixturePlan()
const cramped: Plan = {
  ...long,
  entry: { ...long.entry, zone: null },
  stop: { ...long.stop, price: pair(96_780) },
}
const single: Plan = { ...long, targets: long.targets.slice(0, 1) }
const wide: Plan = {
  ...long,
  entry: { ...long.entry, zone: [pair(95_100), pair(99_500)] },
}

const CASES: [string, Plan][] = [
  ['Long, liquidation off scale', long],
  ['Short, liquidation close', fixtureShortPlan()],
  ['Cramped stop', cramped],
  ['One target', single],
  ['Wide entry zone', wide],
]

const meta = preview.meta({ title: 'Plans/Risk ruler', component: RiskRuler })

export const Gallery = meta.story({
  args: { plan: long, decimals: 1 },
  render: () => (
    <div className="flex flex-col gap-4 p-4">
      {CASES.map(([name, plan]) => (
        <section key={name} className="flex flex-col gap-2">
          <h2 className="text-sm font-medium">{name}</h2>
          <div className="flex flex-wrap gap-4">
            {[320, 640].map((width) => (
              <div key={width} className="rounded-lg border bg-card p-3" style={{ width }}>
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
