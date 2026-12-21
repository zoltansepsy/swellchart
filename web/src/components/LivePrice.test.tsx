import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { LivePrice } from '@/components/LivePrice'

const root = () => document.querySelector('[data-direction]')!
const flashing = (cls: string) => root().querySelector(`.${cls}`) !== null

describe('LivePrice', () => {
  it('shows a dash without a value', () => {
    render(<LivePrice value={null} decimals={2} />)
    expect(screen.getByText('—')).toBeInTheDocument()
  })

  it('formats with the decimals', () => {
    render(<LivePrice value={104250.5} decimals={2} />)
    expect(screen.getByText('104,250.50')).toBeInTheDocument()
  })

  it('does not flash on the first render', () => {
    render(<LivePrice value={100} decimals={0} />)
    expect(root()).toHaveAttribute('data-direction', 'flat')
    expect(flashing('animate-flash-up')).toBe(false)
  })

  it('flashes up and down when the value changes', () => {
    const { rerender } = render(<LivePrice value={100} decimals={0} />)
    rerender(<LivePrice value={101} decimals={0} />)
    expect(root()).toHaveAttribute('data-direction', 'up')
    expect(flashing('animate-flash-up')).toBe(true)
    rerender(<LivePrice value={99} decimals={0} />)
    expect(root()).toHaveAttribute('data-direction', 'down')
    expect(flashing('animate-flash-down')).toBe(true)
  })

  it('does not flash again for an equal value or from a missing one', () => {
    const { rerender } = render(<LivePrice value={null} decimals={0} />)
    rerender(<LivePrice value={100} decimals={0} />)
    expect(root()).toHaveAttribute('data-direction', 'flat')
    rerender(<LivePrice value={100} decimals={0} />)
    expect(root()).toHaveAttribute('data-direction', 'flat')
  })
})
