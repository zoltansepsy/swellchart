import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { RiskRuler } from '@/features/plans/RiskRuler'
import { fixturePlan, fixtureShortPlan } from '@/test/planFixtures'

describe('RiskRuler', () => {
  it('is one image with a sentence, and labels each level', () => {
    const { container } = render(<RiskRuler plan={fixturePlan()} decimals={1} />)
    expect(screen.getByRole('img').getAttribute('aria-label')).toMatch(/^Risk ruler, long/)
    const labels = [...container.querySelectorAll('[data-mark]')].map((n) => n.textContent)
    expect(labels.sort()).toEqual(['Entry', 'Liq ←', 'Stop', 'T1', 'T2', 'T3'])
    expect(container.querySelector('[data-break]')).not.toBeNull()
  })

  it('has no break mark when the liquidation is on scale', () => {
    const { container } = render(<RiskRuler plan={fixtureShortPlan()} decimals={1} />)
    expect(container.querySelector('[data-break]')).toBeNull()
  })
})
