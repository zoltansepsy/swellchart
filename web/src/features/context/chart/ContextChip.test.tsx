import { act, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { LayoutMode } from '@/app/layout'
import { ContextChip } from '@/features/context/chart/ContextChip'
import { queryKeys } from '@/lib/queryKeys'
import type { Releases } from '@/lib/releases'
import { useUi } from '@/stores/ui'
import { instruments, resetStores } from '@/test/fixtures'
import { markedMarketContext } from '@/test/marketContextFixtures'
import { Providers } from '@/test/Providers'
import { dueSoonReleases, outOfDateReleases, quietReleases } from '@/test/releaseFixtures'

const bitcoin = instruments[0]!

beforeEach(resetStores)

function show(data: Releases, layoutMode: LayoutMode) {
  useUi.setState({ layoutMode })
  return render(
    <Providers seed={(c) => c.setQueryData(queryKeys.releases, data)}>
      <ContextChip instrument={bitcoin} />
    </Providers>,
  )
}

describe('ContextChip', () => {
  it('is not there while no release is within a day', () => {
    show(quietReleases, 'phone')
    expect(screen.queryByText(/CPI|Jobs|Fed/)).toBeNull()
  })

  it('says that the calendar may be out of date when no release is within a day', () => {
    show(outOfDateReleases, 'desktop')
    expect(screen.getByText('Calendar may be out of date')).toBeInTheDocument()
  })

  it('names the close release rather than the old calendar', () => {
    show({ ...dueSoonReleases, sources: outOfDateReleases.sources }, 'desktop')
    expect(screen.getByText('CPI in 40 minutes')).toBeInTheDocument()
    expect(screen.queryByText('Calendar may be out of date')).toBeNull()
  })

  it('puts the readings that are not normal before the release', () => {
    useUi.setState({ layoutMode: 'phone' })
    render(
      <Providers
        seed={(c) => {
          c.setQueryData(queryKeys.releases, dueSoonReleases)
          c.setQueryData(queryKeys.marketContext, markedMarketContext)
        }}
      >
        <ContextChip instrument={bitcoin} />
      </Providers>,
    )
    expect(screen.getByRole('button')).toHaveTextContent('Crowded long · Tense · CPI in 40 minutes')
  })

  it('keeps the Bitcoin readings off other markets, not the release', () => {
    render(
      <Providers
        seed={(c) => {
          c.setQueryData(queryKeys.releases, dueSoonReleases)
          c.setQueryData(queryKeys.marketContext, markedMarketContext)
        }}
      >
        <ContextChip instrument={{ ...bitcoin, symbol: 'GC' }} />
      </Providers>,
    )
    expect(screen.getByText('CPI in 40 minutes')).toBeInTheDocument()
    expect(screen.queryByText(/Crowded|Tense/)).toBeNull()
  })

  it('drops the words once the values are over 3 hours old', () => {
    vi.useFakeTimers()
    try {
      render(
        <Providers seed={(c) => c.setQueryData(queryKeys.marketContext, markedMarketContext)}>
          <ContextChip instrument={bitcoin} />
        </Providers>,
      )
      expect(screen.getByText('Crowded long · Tense')).toBeInTheDocument()
      act(() => void vi.advanceTimersByTime(3 * 60 * 60_000 + 60_000))
      expect(screen.queryByText(/Crowded|Tense/)).toBeNull()
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows the readings alone when no release is near', () => {
    useUi.setState({ layoutMode: 'phone' })
    render(
      <Providers seed={(c) => c.setQueryData(queryKeys.marketContext, markedMarketContext)}>
        <ContextChip instrument={bitcoin} />
      </Providers>,
    )
    expect(screen.getByRole('button')).toHaveTextContent(/^Crowded long · Tense$/)
  })

  it.each([
    ['watchlist', 1],
    ['closed', 0],
    ['details', 0],
  ] as const)('scrolls the card only in a panel open on its tab: %s', async (sidePanel, times) => {
    const card = document.body.appendChild(document.createElement('section'))
    card.dataset.contextCard = ''
    card.scrollIntoView = vi.fn()
    show(dueSoonReleases, 'tablet')
    useUi.setState({ sidePanel })
    await userEvent.click(screen.getByRole('button'))
    await new Promise((resolve) => requestAnimationFrame(resolve))
    expect(card.scrollIntoView).toHaveBeenCalledTimes(times)
    card.remove()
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
