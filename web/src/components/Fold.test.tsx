import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { Fold } from '@/components/Fold'
import { useFolds } from '@/components/foldStore'

beforeEach(() => useFolds.setState({}, true))

const fold = (props: { pro?: 'open' | 'closed' } = {}) => (
  <Fold id="targets" title="Targets 2 and 3" summary="104,600.0" {...props}>
    The targets
  </Fold>
)
const line = () => screen.getByRole('button', { name: /Targets 2 and 3/ })

describe('Fold', () => {
  it('starts open, and closed shows its main value', async () => {
    render(fold())
    expect(line()).toHaveAttribute('aria-expanded', 'true')
    expect(screen.queryByText('104,600.0')).toBeNull()
    await userEvent.click(line())
    expect(screen.queryByText('The targets')).toBeNull()
    expect(screen.getByText('104,600.0')).toBeInTheDocument()
  })

  it('keeps what a person chose when it is shown again', async () => {
    const first = render(fold({ pro: 'closed' }))
    expect(line()).toHaveAttribute('aria-expanded', 'false')
    await userEvent.click(line())
    first.unmount()
    render(fold({ pro: 'closed' }))
    expect(line()).toHaveAttribute('aria-expanded', 'true')
  })

  it('keeps a warning in sight when it is closed', async () => {
    render(
      <Fold id="stop" title="Stop" warning={<p role="alert">No stop at Bybit</p>}>
        The details
      </Fold>,
    )
    await userEvent.click(screen.getByRole('button', { name: 'Stop' }))
    expect(screen.queryByText('The details')).toBeNull()
    expect(screen.getByRole('alert')).toHaveTextContent('No stop at Bybit')
  })

  it('has the hint of its term beside the line, not inside it', () => {
    render(
      <Fold id="ruler" title="Risk ruler" term="ruler">
        x
      </Fold>,
    )
    const hint = screen.getByRole('button', { name: 'What is Risk ruler?' })
    expect(screen.getByRole('button', { name: 'Risk ruler' })).not.toContainElement(hint)
  })
})
