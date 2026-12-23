import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ConnectedStaleBanner, StaleDataBanner } from '@/features/live/StaleDataBanner'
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
