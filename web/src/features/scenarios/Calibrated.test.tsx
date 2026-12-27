import { render, screen } from '@testing-library/react'
import type { ReactNode } from 'react'
import { describe, expect, it } from 'vitest'

import { CalibratedShort, CalibratedText } from '@/features/scenarios/Calibrated'
import { countFigure, planFigure } from '@/test/calibrationFixtures'

const text = (node: ReactNode) => render(<>{node}</>).container.textContent

describe('a calibrated figure', () => {
  it('always carries its sample size', () => {
    expect(text(<CalibratedShort figure={countFigure()} />)).toBe(
      'Measured on past counts: 43% reached target 1 (214 cases) ',
    )
    render(<CalibratedShort figure={countFigure()} />)
    expect(
      screen.getAllByRole('button', { name: /Measured on past counts/ })[0],
    ).toBeInTheDocument()
  })

  it('says when past plans were counted', () => {
    expect(text(<CalibratedShort figure={planFigure()} />)).toContain(
      'Measured on past plans: 41% reached target 1 before the stop',
    )
  })

  it('says what was counted, in the words of the contract', () => {
    expect(text(<CalibratedText figure={countFigure()} />)).toBe(
      'Of 214 past counts that price decided, first shown at a similar share of the ranking, 43% reached their first target before price broke the count. 95% interval 36–50%. Counts overlap in time, so the true range is wider.',
    )
    expect(text(<CalibratedText figure={planFigure()} />)).toContain(
      'Of 96 past plans that were closed, made at a similar share of the ranking, 41% reached the first target before the stop.',
    )
  })

  it('says when timeframes were pooled and counts rescored', () => {
    const figure = countFigure({ pooled: true, timeframes: ['1d', '1w'], method: 'rescored' })
    expect(text(<CalibratedText figure={figure} />)).toContain(
      'Measured on 1d and 1w together. Rescored with tuned weights, not replayed.',
    )
  })
})
