/** Why there is no equity to size plans on, when that is not the member's own missing figure. */
import type { Figures } from '@/lib/account'

export interface EquityNote {
  title: string
  text: string
  href: string
  link: string
}

const TITLE = 'No new trade plans for now'

/**
 * null: the member's own figure is missing (or the server is older), which each place says in its
 * own words. `source` is the portfolio's, known before the account is.
 */
export function equityNote(
  figures: Figures | undefined,
  source: 'manual' | 'bybit' | undefined,
): EquityNote | null {
  const bybit = { title: TITLE, href: '/settings/bybit', link: 'Bybit connection' }
  const problem = figures?.equity_problem
  if (problem && problem !== 'no_manual_figure') {
    const text = figures.equity_message ?? ''
    return problem === 'not_positive'
      ? { title: TITLE, text, href: '/settings/risk', link: 'Settings › Risk' }
      : { ...bybit, text }
  }
  if (source !== 'bybit') return null
  return { ...bybit, text: 'Equity comes from your Bybit account, which cannot be used now.' }
}
