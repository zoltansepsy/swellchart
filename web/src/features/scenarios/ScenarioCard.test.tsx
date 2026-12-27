import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { ScenarioCard } from '@/features/scenarios/ScenarioCard'
import { fixtureBars } from '@/test/candles'
import { Providers } from '@/test/Providers'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const s = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })[0]!

describe('ScenarioCard', () => {
  it.each([0, -26_820.57])('shows words for an invalidation at %d, not a price', (price) => {
    render(
      <Providers path="/scenarios">
        <ul>
          <ScenarioCard
            scenario={{ ...s, invalidation: { ...s.invalidation, price } }}
            lastClose={{ price: 100_000, closedAt: Date.now() }}
            decimals={2}
            selected={false}
          />
        </ul>
      </Providers>,
    )
    expect(screen.getByText('Invalid below')).toBeInTheDocument()
    expect(screen.getByText('no level above zero')).toBeInTheDocument()
    expect(screen.getByRole('listitem')).not.toHaveTextContent('26,820')
    // Nor a distance to it in percent.
    expect(screen.getByRole('listitem')).not.toHaveTextContent(/(100\.0|126\.8)%/)
  })

  it('warns in words when the last close is past the invalid level', () => {
    render(
      <Providers path="/scenarios">
        <ul>
          <ScenarioCard
            scenario={{
              ...s,
              direction: 'up',
              invalidation: { ...s.invalidation, price: 101_000 },
            }}
            lastClose={{ price: 100_000, closedAt: Date.now() }}
            decimals={2}
            selected={false}
          />
        </ul>
      </Providers>,
    )
    expect(
      screen.getByText(/The app checks the count again at its next analysis/),
    ).toBeInTheDocument()
    expect(screen.getAllByText('1.0% above the last close').length).toBeGreaterThan(0)
    // Under the invalid level itself, not under a target.
    expect(screen.getByText('Invalid below').closest('div')).toHaveTextContent('this level')
  })

  it('says a target behind the last close is already passed', () => {
    render(
      <Providers path="/scenarios">
        <ul>
          <ScenarioCard
            scenario={{
              ...s,
              direction: 'up',
              waves: s.waves.slice(0, 1).map((w) => ({ ...w, confirmed: false })),
              invalidation: { ...s.invalidation, price: 1 },
              targets: [{ ...s.targets[0]!, zone: [90_000, 99_000] }],
            }}
            lastClose={{ price: 100_000, closedAt: Date.now() }}
            decimals={2}
            selected={false}
          />
        </ul>
      </Providers>,
    )
    expect(screen.getByText(/^Already reached: 1\.0% below the last close$/)).toBeInTheDocument()
  })
})
