import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ConnectedStaleBanner, StaleDataBanner } from '@/features/live/StaleDataBanner'
import type { Account } from '@/lib/account'
import { ago, connected, figures, seedAccount } from '@/test/accountFixtures'
import { instruments, resetStores, withStale } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { useLive } from '@/stores/live'

beforeEach(resetStores)
afterEach(() => vi.useRealTimers())

describe('StaleDataBanner', () => {
  it('renders nothing when data is fresh', () => {
    const { container } = render(<StaleDataBanner feeds={[]} disconnected={false} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('names one stale feed and its last bar', () => {
    render(
      <StaleDataBanner
        feeds={[{ name: 'BTC · CME continuous', lastBarClose: new Date().toISOString() }]}
        disconnected={false}
        timeZone="UTC"
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      /BTC · CME continuous: no new bar since \d\d:\d\d\. Alerts that depend on it are paused\./,
    )
  })

  it('says what delay is normal for a late source', () => {
    render(
      <StaleDataBanner
        feeds={[{ name: 'BTC', lastBarClose: null, delay: 'about 8 h' }]}
        disconnected={false}
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent(
      'BTC: no new bars. This data normally arrives about 8 h late. Alerts that depend on it are paused.',
    )
  })

  it('handles a missing time and several feeds', () => {
    const { rerender } = render(
      <StaleDataBanner feeds={[{ name: 'ES', lastBarClose: null }]} disconnected={false} />,
    )
    expect(screen.getByRole('status')).toHaveTextContent('ES: no new bars.')
    rerender(
      <StaleDataBanner
        feeds={[
          { name: 'ES', lastBarClose: null },
          { name: 'NQ', lastBarClose: null },
        ]}
        disconnected={false}
      />,
    )
    expect(screen.getByRole('status')).toHaveTextContent('2 data feeds are stale: ES, NQ.')
  })

  it('says when live updates are paused', () => {
    render(<StaleDataBanner feeds={[]} disconnected />)
    expect(screen.getByRole('status')).toHaveTextContent(
      'Live updates are paused while the connection is restored.',
    )
  })
})

describe('ConnectedStaleBanner', () => {
  it('shows stale instruments from the query, not feeds without a status', async () => {
    const list = withStale(['BTC@cme-continuous']).map((i) =>
      i.key === 'ES@cme-continuous' ? { ...i, feed_status: null } : i,
    )
    render(
      <Providers instruments={list}>
        <ConnectedStaleBanner />
      </Providers>,
    )
    expect(await screen.findByRole('status')).toHaveTextContent('BTC · CME continuous')
    expect(screen.getByRole('status')).not.toHaveTextContent('ES')
  })

  it('shows nothing for fresh feeds', async () => {
    render(
      <Providers instruments={instruments}>
        <ConnectedStaleBanner />
      </Providers>,
    )
    await Promise.resolve()
    expect(screen.queryByRole('status')).toBeNull()
  })

  it('reports a lost connection only after 10 seconds', () => {
    vi.useFakeTimers()
    render(
      <Providers>
        <ConnectedStaleBanner />
      </Providers>,
    )
    act(() => useLive.getState().setConnection('reconnecting', Date.now()))
    act(() => void vi.advanceTimersByTime(9_000))
    expect(screen.queryByText(/Live updates are paused/)).toBeNull()
    act(() => void vi.advanceTimersByTime(1_500))
    expect(screen.getByText(/Live updates are paused/)).toBeInTheDocument()
    act(() => useLive.getState().setConnection('live'))
    expect(screen.queryByText(/Live updates are paused/)).toBeNull()
  })
})

describe('the Bybit account line', () => {
  const failing = () => ({
    ...connected({ status: 'failing', stale: true, last_sync_at: ago(3600_000) }),
    as_of: new Date().toISOString(),
  })
  const show = (account: Account, path = '/chart') =>
    render(
      <Providers path={path} seed={(c) => seedAccount(c, { account })}>
        <ConnectedStaleBanner />
        <span>after</span>
      </Providers>,
    )

  it('says when the account was last read, and about new plans with its equity', async () => {
    show({ ...failing(), figures: figures({ equity_source: 'bybit' }) })
    const banner = await screen.findByRole('status')
    expect(banner).toHaveTextContent(/Bybit account last read \d+ \w+ \d\d:\d\d\./)
    expect(banner).toHaveTextContent('Position alerts pause until it is read again.')
    expect(banner).toHaveTextContent('New plans use the equity from then.')
    expect(screen.getByRole('link', { name: 'Bybit account' })).toHaveAttribute('href', '/account')
  })

  it('says nothing of new plans with the own figure', async () => {
    show({ ...failing(), figures: figures() })
    expect(await screen.findByRole('status')).not.toHaveTextContent('New plans')
    // The member has to act there either way.
    expect(screen.getByRole('link', { name: 'Bybit account' })).toHaveAttribute('href', '/account')
  })

  it.each<[string, Account, string?]>([
    ['the account screen', failing(), '/account'],
    [
      'a new key being checked',
      connected({ status: 'checking', stale: true, last_sync_at: ago(60_000) }),
    ],
    ['an account never read', connected({ status: 'failing', stale: true, last_sync_at: null })],
    // A tab that slept: the answer was fine when it was given, long ago by the page's clock.
    [
      'an old answer',
      { ...connected({ last_sync_at: ago(3 * 3600_000) }), as_of: ago(3 * 3600_000 - 60_000) },
    ],
  ])('is absent for %s', async (_, account, path) => {
    show(account, path)
    await screen.findByText('after')
    expect(screen.queryByRole('status')).toBeNull()
  })
})
