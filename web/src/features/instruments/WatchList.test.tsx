import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { WatchList } from '@/features/instruments/WatchList'
import { instruments, resetStores, withDelay, withStale } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import { queryKeys } from '@/lib/queryKeys'

beforeEach(resetStores)

describe('WatchList', () => {
  it('lists the instruments and selects one', async () => {
    render(
      <Providers>
        <WatchList />
      </Providers>,
    )
    expect(await screen.findAllByRole('button')).toHaveLength(9)
    await userEvent.click(
      screen.getByRole('button', { name: /^S&P 500 futuresES, CME continuous/ }),
    )
    expect(useUi.getState().instrument).toBe('ES@cme-continuous')
    expect(
      screen.getByRole('button', { name: /^S&P 500 futuresES, CME continuous/ }),
    ).toHaveAttribute('aria-current', 'true')
  })

  it('calls only a CME market "futures"', async () => {
    const gold = instruments.find((i) => i.symbol === 'GC')!
    render(
      <Providers
        seed={(c) =>
          c.setQueryData(queryKeys.instruments, [
            ...instruments,
            { ...gold, key: 'GC@bitstamp-spot', venue: 'bitstamp', kind: 'spot' as const },
          ])
        }
      >
        <WatchList />
      </Providers>,
    )
    expect(await screen.findAllByRole('button', { name: /^Gold futures/ })).toHaveLength(1)
    expect(
      screen.getByRole('button', { name: /^Gold, spot \(Bitstamp\)GC, Bitstamp/ }),
    ).toBeInTheDocument()
  })

  it('marks a stale feed in words', async () => {
    render(
      <Providers instruments={withStale(['BTC@cme-continuous'])}>
        <WatchList />
      </Providers>,
    )
    expect(await screen.findByText('stale')).toBeInTheDocument()
  })

  it('says how late a delayed market is', async () => {
    render(
      <Providers instruments={withDelay(['BTC@cme-continuous'])}>
        <WatchList />
      </Providers>,
    )
    expect(await screen.findByText('Data arrives about 8 h late')).toBeInTheDocument()
    expect(screen.getAllByText(/late/)).toHaveLength(1)
  })

  it('shows a skeleton while loading', async () => {
    render(
      <Providers instruments="loading">
        <WatchList />
      </Providers>,
    )
    expect(await screen.findByRole('status', { name: 'Loading watchlist' })).toBeInTheDocument()
  })

  it('shows the error with a retry', async () => {
    render(
      <Providers instruments="error">
        <WatchList />
      </Providers>,
    )
    expect(await screen.findByRole('heading', { name: 'Not built yet' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    render(
      <Providers instruments={[]}>
        <WatchList />
      </Providers>,
    )
    expect(
      await screen.findByRole('heading', { name: 'No instruments are watched' }),
    ).toBeInTheDocument()
  })
})
