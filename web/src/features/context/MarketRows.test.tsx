import { act, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { ContextCard } from '@/features/context/ContextCard'
import { HistoryLine } from '@/features/context/HistoryLine'
import { formatRatio } from '@/features/context/readings'
import type { MarketContext } from '@/lib/marketContext'
import { queryKeys } from '@/lib/queryKeys'
import { resetStores } from '@/test/fixtures'
import {
  markedMarketContext,
  quietMarketContext,
  refusedMarketContext,
} from '@/test/marketContextFixtures'
import { Providers } from '@/test/Providers'

beforeEach(resetStores)

const show = (data: MarketContext) =>
  render(
    <Providers seed={(c) => c.setQueryData(queryKeys.marketContext, data)}>
      <ContextCard />
    </Providers>,
  )

const row = (name: string) => screen.getByRole('group', { name })

describe('market rows', () => {
  it('show value, word, history and what is counted', () => {
    show(quietMarketContext)
    const crowd = row('Long to short accounts')
    expect(crowd).toHaveTextContent('1.24')
    expect(crowd).toHaveTextContent('Normal')
    expect(crowd).toHaveTextContent(/30 days: from .* average 1\.24/)
    expect(row('Expected swings')).toHaveTextContent('51.3')
  })

  it('name the unit of each reading', () => {
    show(quietMarketContext)
    expect(row('Long to short accounts')).toHaveTextContent('1.24 long per short')
    expect(row('Expected swings')).toHaveTextContent('51.3 % a year')
  })

  it('keep what is counted behind one button', async () => {
    show(quietMarketContext)
    expect(screen.queryByText(/counts accounts/)).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: 'About the market readings' }))
    expect(screen.getByText(/on Binance. It counts accounts, not money./)).toBeInTheDocument()
    expect(screen.getByText(/volatility index/)).toBeInTheDocument()
  })

  it('drop the word once the value is over 3 hours old, even if no new answer came', () => {
    vi.useFakeTimers()
    try {
      show(markedMarketContext)
      expect(screen.getByText('Crowded long')).toBeInTheDocument()
      act(() => void vi.advanceTimersByTime(3 * 60 * 60_000))
      expect(screen.getByText('Crowded long')).toBeInTheDocument()
      act(() => void vi.advanceTimersByTime(60_000))
      expect(screen.queryByText('Crowded long')).toBeNull()
      expect(screen.queryByText('Tense')).toBeNull()
      expect(screen.getAllByText(/: not up to date\.$/)).toHaveLength(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('mark words with the warning colour only', () => {
    show(markedMarketContext)
    expect(within(row('Long to short accounts')).getByText('Crowded long')).toHaveClass(
      'text-warning',
    )
    expect(within(row('Expected swings')).getByText('Tense')).toHaveClass('text-warning')
  })

  it('say that an exchange refuses, and what an admin can do', () => {
    show(refusedMarketContext)
    expect(row('Long to short accounts')).toHaveTextContent(
      'Binance refuses this server. An admin can choose the other source in Settings.',
    )
    expect(row('Expected swings')).toHaveTextContent('not up to date')
  })

  it('show their place while loading', () => {
    render(
      <Providers
        seed={(c) => {
          c.removeQueries({ queryKey: queryKeys.marketContext })
          c.setQueryDefaults(queryKeys.marketContext, {
            queryFn: () => new Promise<never>(() => {}),
          })
        }}
      >
        <ContextCard />
      </Providers>,
    )
    expect(screen.getByRole('status', { name: 'Loading market readings' })).toBeInTheDocument()
  })

  it('say when they cannot be had', async () => {
    render(
      <Providers
        seed={(c) => {
          c.removeQueries({ queryKey: queryKeys.marketContext })
          c.setQueryDefaults(queryKeys.marketContext, {
            queryFn: () => Promise.reject(new Error()),
          })
        }}
      >
        <ContextCard />
      </Providers>,
    )
    expect(
      await screen.findByText('Market readings are not available right now.'),
    ).toBeInTheDocument()
  })

  it('draw no line from one value', () => {
    const { container } = render(
      <HistoryLine
        history={[{ ts: '2026-12-21T15:00:00Z', value: 1 }]}
        mean={1}
        format={formatRatio}
      />,
    )
    expect(container).toBeEmptyDOMElement()
  })
})
