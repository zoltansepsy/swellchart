import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { useUi } from '@/stores/ui'
import { seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { OverlayToggles } from './OverlayToggles'

beforeEach(resetStores)

describe('OverlayToggles', () => {
  it('has a row for positions only with a connected account', async () => {
    const { unmount } = render(
      <Providers>
        <OverlayToggles />
      </Providers>,
    )
    expect(await screen.findByRole('button', { name: /Gaps/ })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Positions' })).toBeNull()
    unmount()
    render(
      <Providers seed={(c) => seedAccount(c)}>
        <OverlayToggles />
      </Providers>,
    )
    const toggle = await screen.findByRole('button', { name: 'Positions' })
    expect(toggle).toHaveAttribute('aria-pressed', 'true')
    await userEvent.click(toggle)
    expect(useUi.getState().showPositions).toBe(false)
  })
})
