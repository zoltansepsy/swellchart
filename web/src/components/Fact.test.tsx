import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { Fact, FactGrid } from '@/components/Fact'

describe('Fact', () => {
  it('is a term and its value in one list, with "≈" and arrows read as words', () => {
    render(
      <FactGrid>
        <Fact term="stop" value="≈ 94,950.0" note="2.1% ↓" />
        <Fact term="invalid" label="Invalid above" value="101,000.0" />
      </FactGrid>,
    )
    const [stop, invalid] = screen.getAllByRole('definition')
    expect(stop).toHaveTextContent('about 94,950.0')
    expect(screen.getAllByText('2.1% below')[0]).toHaveClass('sr-only')
    expect(invalid).toBeDefined()
    expect(screen.getByRole('button', { name: 'What is Stop?' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'What is Invalid above?' })).toBeInTheDocument()
  })
})
