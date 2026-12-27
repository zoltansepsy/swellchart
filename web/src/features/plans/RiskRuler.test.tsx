import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { RiskRuler } from '@/features/plans/RiskRuler'
import { fixturePlan, fixtureShortPlan } from '@/test/planFixtures'

describe('RiskRuler', () => {
  it('is one image with a sentence, and labels each level', () => {
    const { container } = render(<RiskRuler plan={fixturePlan()} decimals={1} />)
    expect(screen.getByRole('img').getAttribute('aria-label')).toMatch(/^Risk ruler, long/)
    const labels = [...container.querySelectorAll('[data-mark]')].map((n) => n.textContent)
    expect(labels.sort()).toEqual([
      'Entry',
      'Liquidation',
      'Stop',
      'Target 1',
      'Target 2',
      'Target 3',
    ])
    expect(container.querySelector('[data-break]')).not.toBeNull()
  })

  it('has no break mark when the liquidation is on scale', () => {
    const { container } = render(<RiskRuler plan={fixtureShortPlan()} decimals={1} />)
    expect(container.querySelector('[data-break]')).toBeNull()
  })

  it('says which target a narrow ruler has no room to name', () => {
    const base = fixturePlan()
    const close = base.targets.map((t, i) => ({
      ...t,
      zone: [101_200 + i * 250, 101_300 + i * 250] as [number, number],
    }))
    render(<RiskRuler plan={{ ...base, targets: close }} decimals={1} />)
    expect(screen.getByText('Target 3 not named here, see below')).toBeInTheDocument()
  })
})
