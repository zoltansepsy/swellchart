import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { stampText } from '@/features/account/text'
import type { Portfolio, PositionRisk } from '@/lib/plans'
import { ago, connected, figures, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { fixturePortfolio } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { PortfolioBanner } from './PortfolioBanner'

beforeEach(resetStores)

const held: PositionRisk = {
  symbol: 'ETHUSDT',
  instrument: null,
  position_idx: 0,
  side: 'long',
  qty: 1,
  risk_usd: 1_071.83,
  basis: 'stop',
}

const withPositions = (over: Partial<Portfolio> = {}): Portfolio =>
  fixturePortfolio({
    equity_usd: 20_000,
    risk_usd: 400,
    risk_pct: 0.02,
    matched_risk_usd: 200,
    positions_risk_usd: 1_071.83,
    total_risk_usd: 1_271.83,
    total_risk_pct: 0.0636,
    unlimited: false,
    positions: [held],
    positions_read_at: ago(60_000),
    positions_old: false,
    ...over,
  })

async function show(portfolio: Portfolio, { compact = false, hasPlans = true } = {}) {
  render(
    <Providers seed={(c) => seedAccount(c, { account: { ...connected(), figures: figures() } })}>
      <PortfolioBanner portfolio={portfolio} compact={compact} hasPlans={hasPlans} />
      <span>after</span>
    </Providers>,
  )
  await screen.findByText('after')
  return document.body.textContent!.replace(/after$/, '')
}

describe('PortfolioBanner', () => {
  it('shows a warning also without equity, with one full stop', async () => {
    const text = await show(
      withPositions({
        equity_usd: null,
        risk_pct: null,
        positions_risk_usd: null,
        total_risk_usd: null,
        unlimited: true,
        warning: 'The loss on ETHUSDT has no fixed limit: no stop closes the whole position',
      }),
    )
    expect(text).toContain('closes the whole position.Plans risk $400.00.')
    expect(text).toContain('Not every open position has a limit.')
    expect(screen.getByRole('status')).toBeInTheDocument()
  })

  it('adds no second full stop', async () => {
    const text = await show(withPositions({ warning: 'Too much.' }))
    expect(text).not.toContain('..')
  })

  it('sums plans and positions under a warning', async () => {
    const text = await show(withPositions({ warning: 'Above your limit' }))
    expect(text).toContain('$1,271.83 at risk of $20,000.00 equity.')
    expect(text).toContain('Plans $400.00 · open positions $1,071.83.')
  })

  it('takes the plans alone from an older server', async () => {
    const text = await show(
      fixturePortfolio({ risk_usd: 620, warning: 'Armed and taken plans risk too much' }),
    )
    expect(text).toContain('$620.00 at risk of $10,000.00 equity.')
    expect(text).not.toContain('open positions')
  })

  it('has a quiet line with positions, and today’s without', async () => {
    expect(await show(withPositions())).toBe(
      'Open positions and plans risk $1,271.83 (6.36% of equity; limit 5%).',
    )
  })

  // A position counted at its margin is a lower bound, so every sum with it is one.
  const atMargin = (over: Partial<Portfolio> = {}) =>
    withPositions({ positions: [{ ...held, basis: 'margin' }], ...over })

  it('says "at least" below the limit when a position counts at its margin', async () => {
    expect(await show(atMargin())).toBe(
      'Open positions and plans risk at least $1,271.83 (at least 6.36% of equity; limit 5%).',
    )
  })

  it('says "at least" above the limit too', async () => {
    const text = await show(atMargin({ warning: 'At risk: at least 6.4% of equity' }))
    expect(text).toContain('At least $1,271.83 at risk of $20,000.00 equity.')
    expect(text).toContain('open positions at least $1,071.83')
  })

  it('has today’s line without positions', async () => {
    expect(await show(fixturePortfolio())).toBe(
      'Armed and taken plans risk $200.00 (2.00% of equity; limit 5%).',
    )
  })

  it.each([false, true])('says from when old figures are (compact %s)', async (compact) => {
    const read = ago(3600_000)
    const text = await show(
      withPositions({
        positions_old: true,
        positions_read_at: read,
        equity_old: true,
        equity_read_at: read,
      }),
      { compact },
    )
    expect(text).toContain(`Positions as read ${stampText(read)}.`)
    expect(text).toContain(`Equity as read ${stampText(read)}.`)
  })

  it('does not repeat what the warning says', async () => {
    const text = await show(
      withPositions({
        positions_old: true,
        warning: 'Above your limit. Positions as read on 2026-12-23 09:50 UTC',
      }),
      { compact: true },
    )
    expect(text.match(/Positions as read/g)).toHaveLength(1)
  })
})
