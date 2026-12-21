import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { TimeframePicker } from '@/app/shell/TimeframePicker'
import { resetStores } from '@/test/fixtures'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)

describe('TimeframePicker', () => {
  it('is one tab stop and moves with the arrow keys', async () => {
    render(<TimeframePicker />)
    expect(screen.getByRole('radio', { name: '1d' })).toHaveAttribute('aria-checked', 'true')
    await userEvent.tab()
    expect(screen.getByRole('radio', { name: '1d' })).toHaveFocus()
    // Held down: Radix moves focus on a timer, and the key must still be down when it does.
    await userEvent.keyboard('{ArrowRight>}')
    await waitFor(() => expect(screen.getByRole('radio', { name: '1w' })).toHaveFocus())
    await userEvent.keyboard('{/ArrowRight}')
    expect(useUi.getState().timeframe).toBe('1w')
    await userEvent.tab()
    expect(document.body).toHaveFocus()
  })
})
