import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it } from 'vitest'

import { MarketCapScreen } from '@/features/marketCap/MarketCapScreen'
import { capKey } from '@/features/marketCap/api'
import { resetStores } from '@/test/fixtures'
import { capData, capPeriods } from '@/test/marketCapFixtures'
import { Providers } from '@/test/Providers'

beforeEach(resetStores)

const show = (over: Parameters<typeof capData>[0] = {}) =>
  render(
    <Providers path="/market-cap" seed={(c) => c.setQueryData(capKey('1d'), capData(over))}>
      <MarketCapScreen />
    </Providers>,
  )
const value = () => screen.getByTestId('cap-value')

describe('the market cap screen', () => {
  it('names the newest value, the start and the source', () => {
    show()
    expect(value()).toHaveTextContent('Total, 10 Jan 2027: 2.090 trillion USD')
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
    expect(value()).toHaveTextContent('Without Bitcoin, 10 Jan 2027: 0.836 trillion USD')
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
    expect(screen.getByRole('status')).toHaveTextContent(/^Not updating since 10 Jan/)
    expect(value()).toHaveTextContent('2.090 trillion USD')
  })
})
