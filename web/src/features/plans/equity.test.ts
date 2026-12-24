import { describe, expect, it } from 'vitest'

import { figures } from '@/test/accountFixtures'
import { equityNote } from './equity'

describe('equityNote', () => {
  const bybit = (problem: 'not_connected' | 'not_read' | 'not_positive') =>
    equityNote(
      figures({
        equity_source: 'bybit',
        equity_usd: null,
        equity_problem: problem,
        equity_message: `${problem}.`,
      }),
      'bybit',
    )

  it.each(['not_connected', 'not_read'] as const)('leads to the connection for %s', (problem) => {
    expect(bybit(problem)).toEqual({
      title: 'No new trade plans for now',
      text: `${problem}.`,
      href: '/settings/bybit',
      link: 'Bybit connection',
    })
  })

  it('leads to the risk settings when the account holds nothing', () => {
    expect(bybit('not_positive')).toMatchObject({ href: '/settings/risk' })
  })

  it('leaves the member’s missing figure to each place’s own words', () => {
    const none = figures({ equity_usd: null, equity_problem: 'no_manual_figure' })
    expect(equityNote(none, 'manual')).toBeNull()
    expect(equityNote(undefined, undefined)).toBeNull()
  })

  it('never offers the own figure while the account is not known', () => {
    expect(equityNote(undefined, 'bybit')?.href).toBe('/settings/bybit')
  })
})
