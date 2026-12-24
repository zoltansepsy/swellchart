import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { ApiError } from '@/lib/api'
import type { Account } from '@/lib/account'
import { ago, connected, figures, notConnected, seedAccount } from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import { seedError } from '@/test/seed'
import { EquityPanel } from './EquityPanel'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

async function show(account: Account) {
  render(
    <Providers seed={(c) => seedAccount(c, { account })}>
      <EquityPanel riskPerTrade={0.01} />
    </Providers>,
  )
  return screen.findByRole('region', { name: 'Equity for new plans' })
}

const rows = (panel: HTMLElement) => [...panel.querySelectorAll('li')].map((li) => li.textContent!)

describe('EquityPanel', () => {
  it('shows both figures and marks the one in use', async () => {
    const [own, bybit] = rows(await show({ ...connected(), figures: figures() }))
    expect(own).toBe('My own figureIn use$15,000.00One plan risks $150.00 at 1%')
    expect(bybit).toContain('$20,000.00')
    expect(bybit).toContain('One plan risks $200.00 at 1%')
    expect(bybit).not.toContain('In use')
  })

  it('never shows the own figure as in use with the Bybit source', async () => {
    const panel = await show({
      ...notConnected,
      figures: figures({
        equity_source: 'bybit',
        equity_usd: null,
        equity_problem: 'not_connected',
        equity_message: 'Equity comes from your Bybit account, and none is connected.',
        bybit_equity_usd: null,
        bybit_equity_read_at: null,
      }),
    })
    const [own, bybit] = rows(panel)
    expect(own).not.toContain('In use')
    expect(bybit).toContain('Bybit accountIn use')
    expect(bybit).toContain('Not connected. With this source, no plans are made')
    expect(panel).toHaveTextContent('Equity comes from your Bybit account, and none is connected.')
  })

  it.each([
    ['not read', { bybit_equity_usd: null, bybit_equity_read_at: null }, 'Not read yet.'],
    ['holds nothing', { bybit_equity_usd: 0 }, 'Plans cannot be sized on this.'],
    [
      'is old',
      { bybit_equity_old: true, bybit_equity_read_at: ago(3 * 3600_000) },
      'Old: read 3 h ago',
    ],
  ])('says when the account %s', async (_, changes, text) => {
    const panel = await show({ ...connected(), figures: figures(changes) })
    expect(rows(panel)[1]).toContain(text)
  })

  it.each([
    ['bybit', true],
    ['manual', false],
  ] as const)('with the %s source, says new plans use an old figure: %s', async (source, says) => {
    const changes = { equity_source: source, bybit_equity_old: true }
    const panel = await show({ ...connected(), figures: figures(changes) })
    expect(rows(panel)[1]!.includes('New plans still use this figure')).toBe(says)
  })

  it('says nothing of an own figure that is not set', async () => {
    const panel = await show({ ...connected(), figures: figures({ manual_equity_usd: null }) })
    expect(rows(panel)[0]).toBe('My own figureIn useNot set')
  })

  it('is absent with an older server', async () => {
    render(
      <Providers seed={(c) => seedAccount(c, { account: connected() })}>
        <EquityPanel riskPerTrade={0.01} />
        <p>after</p>
      </Providers>,
    )
    await screen.findByText('after')
    expect(screen.queryByRole('region')).toBeNull()
  })

  it('offers to try again when the account cannot be loaded', async () => {
    const calls = fakeApi({ 'GET /account': [200, { ...connected(), figures: figures() }] })
    render(
      <Providers
        seed={(c) => {
          c.removeQueries({ queryKey: accountKeys.status })
          seedError(c, accountKeys.status, new ApiError(500, 'no'))
        }}
      >
        <EquityPanel riskPerTrade={0.01} />
      </Providers>,
    )
    expect(await screen.findByText('Your Bybit equity could not be loaded.')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(await screen.findByText('My own figure')).toBeInTheDocument()
    expect(calls).toHaveLength(1)
  })
})
