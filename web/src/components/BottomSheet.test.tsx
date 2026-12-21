import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'

import { BottomSheet } from '@/components/BottomSheet'

function setup(onOpenChange = vi.fn()) {
  render(
    <BottomSheet open onOpenChange={onOpenChange} title="Trade plan" description="Plan details">
      <p>Body</p>
    </BottomSheet>,
  )
  return onOpenChange
}

describe('BottomSheet', () => {
  it('is a dialog named by its title', () => {
    setup()
    expect(screen.getByRole('dialog', { name: 'Trade plan' })).toBeInTheDocument()
    expect(screen.getByText('Body')).toBeInTheDocument()
  })

  it('cycles snap points with the handle', async () => {
    setup()
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('data-snap', '0')
    await userEvent.click(screen.getByRole('button', { name: 'Expand sheet' }))
    expect(dialog).toHaveAttribute('data-snap', '1')
    await userEvent.click(screen.getByRole('button', { name: 'Collapse sheet' }))
    expect(dialog).toHaveAttribute('data-snap', '0')
  })

  it('closes with Escape', async () => {
    const onOpenChange = setup()
    await userEvent.keyboard('{Escape}')
    expect(onOpenChange).toHaveBeenCalledWith(false)
  })

  it('renders nothing when closed', () => {
    render(
      <BottomSheet open={false} onOpenChange={() => {}} title="Closed">
        x
      </BottomSheet>,
    )
    expect(screen.queryByRole('dialog')).toBeNull()
  })
})
