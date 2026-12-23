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
            lastClose={100_000}
            decimals={2}
            selected={false}
          />
        </ul>
      </Providers>,
    )
    expect(screen.getByText('Inv: no level above zero')).toBeInTheDocument()
    expect(screen.getByRole('listitem')).not.toHaveTextContent('26,820')
    // Nor a distance to it in percent.
    expect(screen.getByRole('listitem')).not.toHaveTextContent(/(100\.0|126\.8)%/)
  })
})
