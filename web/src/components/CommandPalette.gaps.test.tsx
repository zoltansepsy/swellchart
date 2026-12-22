import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { CommandPalette } from '@/components/CommandPalette'
import { gapKeys } from '@/features/gaps/api'
import { resetStores } from '@/test/fixtures'
import { fixtureGap, gapPage } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

beforeEach(() => {
  resetStores()
  useUi.setState({ paletteOpen: true })
})

const query = {
  kind: ['cme_session', 'maintenance'],
  tier: ['primary'],
  status: ['open', 'partial'],
  limit: 200,
} as const

function renderPalette(gaps = [fixtureGap({ id: 1 }), fixtureGap({ id: 2, distance_pct: 0.002 })]) {
  render(
    <Providers
      seed={(c) => {
        c.setQueryData(
          gapKeys.list({
            ...query,
            kind: [...query.kind],
            tier: [...query.tier],
            status: [...query.status],
          }),
          gapPage(gaps),
        )
      }}
    >
      <CommandPalette />
    </Providers>,
  )
}

describe('CommandPalette gap groups', () => {
  it('sets the pivot sensitivity', async () => {
    renderPalette()
    const dialog = await screen.findByRole('dialog')
    await userEvent.click(within(dialog).getByText('Pivots medium'))
    expect(useUi.getState().pivotSensitivity).toBe('medium')
  })

  it('lists the open gaps nearest to the price and selects one', async () => {
    renderPalette()
    const dialog = await screen.findByRole('dialog')
    const items = within(dialog).getAllByText(/^BTC · /)
    // The 0.2% gap is nearer than the 1.2% one.
    expect(items[0]).toHaveTextContent('+0.2%')
    await userEvent.click(items[0]!)
    expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '2' })
    expect(useUi.getState().paletteOpen).toBe(false)
  })

  it('leaves the group out when there are no open gaps', async () => {
    renderPalette([])
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).queryByText('Open gaps')).toBeNull()
  })
})
