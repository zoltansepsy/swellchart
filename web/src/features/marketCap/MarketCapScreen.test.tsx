import type { QueryClient } from '@tanstack/react-query'
import { act, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { WatchList } from '@/features/instruments/WatchList'
import { MarketCapScreen } from '@/features/marketCap/MarketCapScreen'
import { capKey } from '@/features/marketCap/api'
import { amount, gridValues } from '@/features/marketCap/series'
import { resetStores } from '@/test/fixtures'
import { capData, capPeriods } from '@/test/marketCapFixtures'
import { Providers } from '@/test/Providers'
import { FIRST } from '@/features/help/search'
import { hints, unlisted } from '@/test/helpHints'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

const show = (over: Parameters<typeof capData>[0] = {}) =>
  render(
    <Providers path="/market-cap" seed={(c) => c.setQueryData(capKey('1d'), capData(over))}>
      <MarketCapScreen />
    </Providers>,
  )
const value = () => screen.getByTestId('cap-value')

describe('the market cap screen', () => {
  it('lists every word it has a hint for in the help panel', () => {
    show()
    expect(unlisted('market-cap')).toEqual([])
    expect(hints()).toEqual(expect.arrayContaining([...FIRST['market-cap']]))
  })

  it('names the newest value, the start and the source', () => {
    show()
    expect(value()).toHaveTextContent('Total 2.090 trillion USD')
    expect(value()).toHaveTextContent('10 Jan 2027 · last sample 10 Jan, 23:55 UTC · still running')
    expect(screen.getByText(/Samples every 5 minutes since 17 Aug 2017/)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'CoinMarketCap' })).toHaveAttribute(
      'href',
      'https://coinmarketcap.com',
    )
    expect(screen.getByText(/Faulty samples of the source are left out/)).toBeInTheDocument()
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
  })

  it('takes Bitcoin out in the other view', async () => {
    show()
    await userEvent.click(screen.getByRole('radio', { name: 'Without Bitcoin' }))
    expect(value()).toHaveTextContent('Without Bitcoin 836.0 billion USD')
    expect(value()).toHaveTextContent('10 Jan 2027 · last sample 10 Jan, 23:55 UTC · still running')
  })

  it('breaks the line where a day has no sample', () => {
    const periods = capPeriods(10).filter((_, i) => i !== 4)
    show({ periods })
    expect(screen.getAllByTestId('cap-part')).toHaveLength(2)
  })

  it('shows one sample as a dot, with nothing to pick', () => {
    show({ periods: capPeriods(1) })
    expect(screen.getAllByTestId('cap-part')).toHaveLength(1)
    expect(screen.queryByRole('slider')).not.toBeInTheDocument()
  })

  it('says when there are no samples', () => {
    show({ periods: [], state: 'waiting', collected_since: null })
    expect(screen.getByText('No samples to show')).toBeInTheDocument()
  })

  it('says since when the source is not updating, and keeps the line', () => {
    show({ state: 'not_updating', not_updating_since: '2027-01-10T08:00:00Z' })
    expect(screen.getByRole('status')).toHaveTextContent(
      'Not updating since 10 Jan 2027, 08:00 UTC.',
    )
    expect(value()).toHaveTextContent('2.090 trillion USD')
  })

  it('says when the newest samples are left out', () => {
    show({ state: 'newest_left_out', shown_until: '2027-01-10T08:05:00Z' })
    expect(screen.getByRole('status')).toHaveTextContent(
      'The newest samples look wrong and are not shown. Last one shown: 10 Jan, 08:05 UTC.',
    )
  })

  it('keeps the old line, dimmed, while another period loads', async () => {
    vi.stubGlobal('fetch', () => new Promise(() => {}))
    show()
    await userEvent.click(screen.getByRole('radio', { name: '1w' }))
    expect(screen.getByRole('status')).toHaveTextContent('Loading 1w')
    expect(value()).toHaveTextContent('10 Jan 2027')
  })

  it('says when a refresh fails, and keeps what it has', async () => {
    vi.stubGlobal('fetch', () => Promise.reject(new TypeError('offline')))
    let client: QueryClient | undefined
    render(
      <Providers
        path="/market-cap"
        seed={(c) => {
          client = c
          c.setQueryData(capKey('1d'), capData({ as_of: '2027-01-10T09:30:00Z' }))
        }}
      >
        <MarketCapScreen />
      </Providers>,
    )
    await act(() => client!.refetchQueries({ queryKey: capKey('1d') }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Could not refresh, as of 10 Jan 2027, 09:30 UTC.',
    )
    expect(value()).toBeInTheDocument()
  })

  it('draws round grid lines and dates under the line', () => {
    show()
    expect(screen.getAllByTestId('cap-grid').length).toBeGreaterThanOrEqual(3)
    expect(screen.getAllByTestId('cap-date')).toHaveLength(5)
    expect(screen.getByText(/1w shows everything since 2017/)).toBeInTheDocument()
  })

  it('reads the point pressed on the line', () => {
    show({ periods: capPeriods(11) })
    const plot = screen.getByTestId('cap-plot')
    plot.getBoundingClientRect = () => ({ left: 0, width: 100 }) as DOMRect
    fireEvent.pointerDown(plot, { clientX: 0 })
    expect(value()).toHaveTextContent('31 Dec 2026 · last sample 31 Dec, 23:55 UTC')
  })
})

describe('the watch list row', () => {
  it('is the current one on its screen, and is there with no market watched', () => {
    render(
      <Providers path="/market-cap" instruments={[]}>
        <WatchList />
      </Providers>,
    )
    expect(screen.getByRole('link', { name: /Total market cap, all crypto/ })).toHaveAttribute(
      'aria-current',
      'page',
    )
  })
})

describe('amounts and grid values', () => {
  it('are billions below a trillion, and round', () => {
    expect(amount(68.4e9)).toBe('68.4 billion USD')
    expect(gridValues(1.601e12, 4.277e12)).toEqual([2e12, 3e12, 4e12])
    expect(gridValues(0.737e12, 1.79e12).map((v) => v / 1e12)).toEqual([0.9, 1.2, 1.5])
  })
})
