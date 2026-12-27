import { render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ReliabilityChart } from '@/features/backtests/report/ReliabilityChart'
import { fixtureReliability } from '@/test/backtestFixtures'

// jsdom lays nothing out, and a chart without a width draws nothing.
beforeEach(() => vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(600))
afterEach(() => vi.restoreAllMocks())

describe('ReliabilityChart', () => {
  it('draws small likelihoods on an axis that ends at 20%, the equal line too', () => {
    const { bins } = fixtureReliability(400, {})
    render(<ReliabilityChart title="Counts" bins={bins} xLabel="Likelihood" />)
    const chart = screen.getByRole('img', { name: /Counts/ })
    const texts = [...chart.querySelectorAll('text')].map((t) => t.textContent)
    expect(texts).toContain('20%')
    expect(texts).toContain('15%')
    // The plot is the 480 px chart less its margins: 404 by 240.
    const equal = chart.querySelector('line[stroke-dasharray]')!
    expect(Number(equal.getAttribute('x2'))).toBeCloseTo(404)
    expect(Number(equal.getAttribute('y2'))).toBeCloseTo(240 * 0.8)
    const first = chart.querySelector('circle')!
    expect(Number(first.getAttribute('cx'))).toBeCloseTo((404 * bins[0]!.mean_confidence) / 0.2)
  })
})
