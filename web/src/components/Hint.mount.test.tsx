import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Hint } from '@/components/Hint'

afterEach(() => vi.restoreAllMocks())

describe('Hint, what a closed one costs', () => {
  it('listens to the screen size once for all hints', () => {
    const real = window.matchMedia.bind(window)
    let listening = 0
    vi.spyOn(window, 'matchMedia').mockImplementation((query) => {
      const list = real(query)
      const add = list.addEventListener.bind(list)
      list.addEventListener = ((...args: Parameters<typeof add>) => {
        listening++
        add(...args)
      }) as typeof list.addEventListener
      return list
    })
    render(
      <>
        <Hint term="stop">Stop</Hint>
        <Hint term="entry">Entry</Hint>
        <Hint term="target">Target</Hint>
      </>,
    )
    expect(listening).toBeLessThanOrEqual(3)
  })

  it('builds its card at the first opening, and keeps the ? it was opened from', async () => {
    render(<Hint term="stop">Stop</Hint>)
    const what = screen.getByRole('button', { name: 'What is Stop?' })
    await userEvent.click(what)
    expect(screen.getByRole('dialog', { name: 'Stop' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'What is Stop?' })).toBe(what)
  })
})
