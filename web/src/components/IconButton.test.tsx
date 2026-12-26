import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Search } from 'lucide-react'
import { describe, expect, it, vi } from 'vitest'

import { IconButton } from '@/components/IconButton'
import { TooltipProvider } from '@/components/ui/tooltip'

const show = () =>
  render(
    <TooltipProvider delayDuration={0}>
      <IconButton label="Search" shortcut="Ctrl K">
        <Search />
      </IconButton>
    </TooltipProvider>,
  )
const button = () => screen.getByRole('button', { name: 'Search' })
const tooltip = () => screen.queryByRole('tooltip')

describe('IconButton', () => {
  it('shows its name and key on keyboard focus, and Esc hides them', async () => {
    const user = userEvent.setup()
    show()
    await user.tab()
    expect(tooltip()).toHaveTextContent('Search, Ctrl K')
    await user.keyboard('{Escape}')
    expect(tooltip()).toBeNull()
  })

  it('shows them when the pointer rests on it', async () => {
    vi.useFakeTimers()
    show()
    fireEvent.pointerMove(button(), { pointerType: 'mouse' })
    await act(() => vi.advanceTimersByTimeAsync(1))
    expect(tooltip()).toHaveTextContent('Search, Ctrl K')
    vi.useRealTimers()
  })

  it('shows nothing on a tap', async () => {
    show()
    await userEvent.setup().pointer({ keys: '[TouchA]', target: button() })
    expect(tooltip()).toBeNull()
  })
})
