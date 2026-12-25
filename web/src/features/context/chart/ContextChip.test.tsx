import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import type { LayoutMode } from '@/app/layout'
import { ContextChip } from '@/features/context/chart/ContextChip'
import { queryKeys } from '@/lib/queryKeys'
import type { Releases } from '@/lib/releases'
import { useUi } from '@/stores/ui'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases, quietReleases } from '@/test/releaseFixtures'

beforeEach(resetStores)

function show(data: Releases, layoutMode: LayoutMode) {
  useUi.setState({ layoutMode })
  return render(
    <Providers seed={(c) => c.setQueryData(queryKeys.releases, data)}>
      <ContextChip />
    </Providers>,
  )
}

describe('ContextChip', () => {
  it('is not there while no release is within a day', () => {
    show(quietReleases, 'phone')
    expect(screen.queryByText(/CPI|Jobs|Fed/)).toBeNull()
  })

  it('is plain text on a desktop, where the card is in view', () => {
    show(dueSoonReleases, 'desktop')
    expect(screen.getByText('CPI in 40 minutes')).toBeInTheDocument()
    expect(screen.queryByRole('button')).toBeNull()
  })

  it.each([
    ['phone', { marketSheetOpen: true }],
    ['tablet', { sidePanel: 'watchlist' }],
  ] as const)('opens the panel with the card on a %s', async (layout, opened) => {
    show(dueSoonReleases, layout)
    await userEvent.click(screen.getByRole('button', { name: /^CPI in 40 minutes/ }))
    expect(useUi.getState()).toMatchObject(opened)
  })
})
