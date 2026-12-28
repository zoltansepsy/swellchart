import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { PivotPicker } from '@/app/shell/PivotPicker'
import { resetStores } from '@/test/fixtures'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)

describe('PivotPicker', () => {
  it('starts off and sets the store on click', async () => {
    render(<PivotPicker />)
    expect(screen.getByRole('radiogroup', { name: 'Swing points' })).toBeInTheDocument()
    expect(screen.getByRole('radio', { name: 'Off' })).toHaveAttribute('aria-checked', 'true')
    await userEvent.click(screen.getByRole('radio', { name: 'Medium' }))
    expect(useUi.getState().pivotSensitivity).toBe('medium')
  })

  it('moves with the arrow keys, as one tab stop', async () => {
    render(<PivotPicker />)
    await userEvent.tab()
    expect(screen.getByRole('radio', { name: 'Off' })).toHaveFocus()
    await userEvent.keyboard('{ArrowRight>}')
    await waitFor(() => expect(screen.getByRole('radio', { name: 'Coarse' })).toHaveFocus())
    await userEvent.keyboard('{/ArrowRight}')
    expect(useUi.getState().pivotSensitivity).toBe('coarse')
    await userEvent.tab()
    expect(document.body).toHaveFocus()
  })
})
