import { render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import { MarketPanel } from '@/app/shell/MarketPanel'
import { Providers } from '@/test/Providers'

describe('MarketPanel', () => {
  it('shows the watch list first, then market mood', async () => {
    render(
      <Providers>
        <MarketPanel />
      </Providers>,
    )
    const watchlist = screen.getByRole('heading', { name: 'Watchlist' })
    const mood = await screen.findByRole('region', { name: 'Market mood' })
    expect(watchlist.compareDocumentPosition(mood)).toBe(Node.DOCUMENT_POSITION_FOLLOWING)
  })
})
