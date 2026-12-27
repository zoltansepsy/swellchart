import type { QueryClient } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Account, Position } from '@/lib/account'
import type { Match } from '@/lib/matches'
import type { Plan, PlanPosition as Held } from '@/lib/plans'
import { accountKeys } from '@/features/account/queries'
import { matchKeys } from '@/features/matches/queries'
import { ago, connected, position, seedAccount } from '@/test/accountFixtures'
import { resetStores } from '@/test/fixtures'
import { match, matchList } from '@/test/matchFixtures'
import { fixturePlan, fixtureTakenPlan, planPosition } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { PlanPosition } from './PlanPosition'

beforeEach(resetStores)

interface Seed {
  account?: Account
  positions?: Position[] | null
  matches?: Match[] | null
}

function show(plan: Plan, { account = connected(), positions = [], matches = [] }: Seed = {}) {
  return render(
    <Providers
      seed={(c) => {
        seedAccount(c, { account, positions })
        if (matches) c.setQueryData(matchKeys.list, matchList(matches))
      }}
    >
      <PlanPosition plan={plan} decimals={1} />
      <p>after</p>
    </Providers>,
  )
}

const taken = (changes: Partial<Held> = {}) => fixtureTakenPlan({ position: planPosition(changes) })

async function rows(changes: Partial<Held> = {}, seed?: Seed) {
  show(taken(changes), seed)
  const box = await screen.findByRole('region', { name: 'Your position at Bybit' })
  const facts = [...box.querySelectorAll('dl > div')].map((fact) => [
    fact.querySelector('dt span span')!.textContent!,
    [...fact.querySelectorAll('dd')].map((dd) => dd.textContent).join(' | '),
  ])
  return { box, row: Object.fromEntries(facts) as Record<string, string> }
}

describe('PlanPosition', () => {
  it('sets the position beside the plan', async () => {
    const { row } = await rows()
    expect(row).toEqual({
      'Your entry': '101,250.0 | planned 96,980.0',
      'Your size': '0.12 BTC | planned 0.047 BTC',
      'Your stop': '98,000.0 | for the whole position, planned 94,950.0',
      'Your liquidation': '91,420.0',
      'At risk': '$212.20 | if the stop is hit, planned $99.82',
    })
  })

  it.each([
    [{ stop_covers_all: false }, 'Your stop', '98,000.0 | for part of it, planned 94,950.0'],
    [{ stop: null }, 'Your stop', 'No fixed stop | planned 94,950.0'],
    [{ liq_price: null }, 'Your liquidation', 'Not given by Bybit'],
    [
      { risk_basis: 'liquidation' as const },
      'At risk',
      '$212.20 | up to the liquidation price, planned $99.82',
    ],
    [
      { risk_basis: 'margin' as const, liq_price: null },
      'At risk',
      'At least $212.20 | its margin: Bybit gives no liquidation price, planned $99.82',
    ],
    [
      { risk_basis: 'unlimited' as const, risk_usd: null, stop: null },
      'At risk',
      'No fixed limit | because there is no fixed stop',
    ],
    [
      {
        risk_basis: 'unlimited' as const,
        risk_usd: null,
        stop_covers_all: false,
        auto_add_margin: true,
      },
      'At risk',
      'No fixed limit | because no stop closes all of it and auto-add margin is on',
    ],
    [
      { risk_basis: 'unknown' as const, risk_usd: null, stop: null },
      'At risk',
      'Not known | there is no fixed stop, and Bybit gives no liquidation price or margin to measure by',
    ],
  ])('writes %o', async (changes, label, text) => {
    expect((await rows(changes)).row[label]).toBe(text)
  })

  it('calls a cross margin liquidation price an estimate', async () => {
    const { row } = await rows({}, { account: connected({ margin_mode: 'cross' }) })
    expect(row['Your liquidation']).toMatch(/^≈ 91,420\.0.*an estimate$/)
  })

  it('compares no size or risk with one plan when plans share the position', async () => {
    const { box, row } = await rows({ shared_with: [12, 14] })
    expect(row['Your size']).toBe('0.12 BTC')
    expect(row['At risk']).toBe('$212.20 | if the stop is hit')
    expect(box).toHaveTextContent('Plans #12 and #14 are on this position too.')
  })

  it.each([
    ['the server says so', { old: true, read_at: ago(3 * 3600_000) }],
    ['the answer has grown old on the page', { old: false, read_at: ago(3 * 3600_000) }],
  ])('is old when %s', async (_, changes) => {
    const { box } = await rows(changes)
    expect(box).toHaveTextContent('Old: read 3 h ago')
    expect(box).toHaveClass('text-muted-foreground')
  })

  it('shows nothing for a plan that is not taken, or from an older server', async () => {
    show(fixturePlan({ position: planPosition() }))
    await screen.findByText('after')
    expect(screen.queryByRole('region')).toBeNull()
  })

  const none = () => fixtureTakenPlan({ position: null })
  const line = /Bybit shows no open long position in BTCUSDT\./

  it('says that nothing is open', async () => {
    show(none())
    expect(await screen.findByText(line)).toBeInTheDocument()
  })

  it.each<[string, Plan, Seed]>([
    ['an older server', fixtureTakenPlan(), {}],
    ['another market', fixtureTakenPlan({ position: null, instrument: 'BTC@cme-continuous' }), {}],
    ['no account', none(), { account: { available: true, worker_ips: [], connection: null } }],
    ['never fully read', none(), { account: connected({ last_sync_at: null }) }],
    ['an old account', none(), { account: connected({ stale: true }) }],
    ['a trade to confirm', none(), { matches: [match({ plan_id: 103 })] }],
    // The API gives no position to a plan of an earlier trade.
    ['a position is open after all', none(), { positions: [position()] }],
    ['matches not known', none(), { matches: null }],
    // An old list may miss a position opened since it was read.
    [
      'an old list',
      none(),
      { positions: [position({ instrument: 'ETHUSDT@bybit-perp', read_at: ago(3600_000) })] },
    ],
  ])('does not say that for %s', async (_, plan, seed) => {
    show(plan, seed)
    await screen.findByText('after')
    expect(screen.queryByText(line)).toBeNull()
  })

  it('does not say that when the positions request fails', async () => {
    vi.stubGlobal('fetch', async () => new Response('{}', { status: 500 }))
    let client!: QueryClient
    render(
      <Providers
        seed={(c) => {
          client = c
          seedAccount(c, { account: connected(), positions: [] })
          c.setQueryData(matchKeys.list, matchList([]))
        }}
      >
        <PlanPosition plan={none()} decimals={1} />
      </Providers>,
    )
    expect(await screen.findByText(line)).toBeInTheDocument()
    await act(() => client.refetchQueries({ queryKey: accountKeys.positions }))
    await waitFor(() => expect(screen.queryByText(line)).toBeNull())
    vi.unstubAllGlobals()
  })
})
