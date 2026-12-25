import { render, screen, within } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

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
    const crowd = row('Long/short accounts')
    expect(crowd).toHaveTextContent('1.24')
    expect(crowd).toHaveTextContent('Normal')
    expect(crowd).toHaveTextContent('on Binance. It counts accounts, not money.')
    expect(crowd).toHaveTextContent(/30 days: from .* average 1\.24/)
    expect(row('Implied volatility')).toHaveTextContent('51.3')
  })

  it('mark words with the warning colour only', () => {
    show(markedMarketContext)
    expect(within(row('Long/short accounts')).getByText('Crowded long')).toHaveClass('text-warning')
    expect(within(row('Implied volatility')).getByText('Tense')).toHaveClass('text-warning')
  })

  it('say that an exchange refuses, and what an admin can do', () => {
    show(refusedMarketContext)
    expect(row('Long/short accounts')).toHaveTextContent(
      'Binance refuses this server. An admin can choose the other source in Settings.',
    )
    expect(row('Implied volatility')).toHaveTextContent('not up to date')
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
