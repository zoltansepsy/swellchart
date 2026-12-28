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

  const points = [0.1, 0.3, 0.5].map((at, i) => ({
    ...fixtureReliability(400, {}).bins[0]!,
    mean_confidence: at,
    n: [1200, 40, 7][i]!,
  }))

  it('writes the number of cases at each point, and says what it is', () => {
    render(<ReliabilityChart title="Counts" bins={points} xLabel="Share" />)
    const texts = [...screen.getByRole('img', { name: /Counts/ }).querySelectorAll('text')]
    expect(texts.map((t) => t.textContent)).toEqual(expect.arrayContaining(['1,200', '40', '7']))
    expect(screen.getByText(/The number at a point is its number of cases\./)).toBeInTheDocument()
  })

  it('leaves the numbers to the table where the points stand too close', () => {
    const close = points.map((b, i) => ({ ...b, mean_confidence: 0.3 + i / 100 }))
    render(<ReliabilityChart title="Counts" bins={close} xLabel="Share" />)
    const texts = [...screen.getByRole('img', { name: /Counts/ }).querySelectorAll('text')]
    expect(texts.map((t) => t.textContent)).not.toContain('1,200')
    expect(screen.queryByText(/The number at a point/)).not.toBeInTheDocument()
  })
})
