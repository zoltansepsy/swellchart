import { TriangleAlert } from 'lucide-react'
import { Link } from 'react-router'

import { Hint } from '@/components/Hint'
import { useAccount } from '@/features/account/queries'
import { readLongAgo } from '@/features/account/freshness'
import { stampText } from '@/features/account/text'
import { useServerNow } from '@/features/account/useServerNow'
import { label } from '@/features/help/terms'
import { equityNote } from '@/features/plans/equity'
import { formatShare, formatUsd } from '@/features/plans/format'
import type { Portfolio } from '@/lib/plans'

const percent = (fraction: number) => `${Number((fraction * 100).toFixed(2))}%`

const link = 'underline underline-offset-4 hover:text-foreground'

/** The server's warnings end with or without a full stop. */
const sentence = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`)

/** When the figures are old, from when they are, unless the warning says it. */
function asRead(portfolio: Portfolio, at: number): string {
  const { warning, positions, positions_old, positions_read_at, equity_old, equity_read_at } =
    portfolio
  const notes: string[] = []
  const old = (flag: boolean | undefined, read: string | null | undefined): read is string =>
    !!read && (!!flag || readLongAgo(read, at))
  if (
    (positions?.length ?? 0) > 0 &&
    old(positions_old, positions_read_at) &&
    !warning?.includes('Positions as read')
  ) {
    notes.push(`Positions as read ${stampText(positions_read_at)}.`)
  }
  if (old(equity_old, equity_read_at) && !warning?.includes('Equity as read')) {
    notes.push(`Equity as read ${stampText(equity_read_at)}.`)
  }
  return notes.join(' ')
}

/**
 * The portfolio guard (spec: Trade planner › Portfolio guard): armed and taken plans' risk, and the
 * open positions', against the limit. A warning shows also without equity. Without equity and
 * warning it says why there is none; `hasPlans` false leaves that to the empty state.
 */
export function PortfolioBanner({
  portfolio,
  compact,
  hasPlans,
}: {
  portfolio: Portfolio
  compact?: boolean
  hasPlans: boolean
}) {
  const at = useServerNow()
  const figures = useAccount().data?.figures
  const { equity_usd: equity, risk_usd: risk, risk_pct: share, limit, warning } = portfolio
  const positions = portfolio.positions?.length ?? 0
  const notes = asRead(portfolio, at)
  // A position counted at its margin can lose more: every sum with it is a lower bound.
  const atLeast = portfolio.positions?.some((p) => p.basis === 'margin') ? 'at least ' : ''

  if (warning) {
    if (compact) {
      return (
        <p role="status" className="flex items-center gap-1.5 text-xs">
          <TriangleAlert aria-hidden className="size-3.5 shrink-0 text-warning" />
          <span>
            <strong className="font-medium">Portfolio guard:</strong> {warning}
            {notes && ` ${notes}`}
          </span>
        </p>
      )
    }
    // null (no fixed limit) and undefined (an older server) are not the same.
    const total = portfolio.total_risk_usd === undefined ? risk : (portfolio.total_risk_usd ?? risk)
    return (
      <div
        role="status"
        className="flex gap-2 rounded-lg border border-warning/60 bg-warning/10 p-3 text-sm"
      >
        <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
        <div className="flex min-w-0 flex-col gap-1">
          <strong className="font-medium">
            <Hint term="portfolio-guard">{label('portfolio-guard')}</Hint>
          </strong>
          <p>{sentence(warning)}</p>
          {portfolio.unlimited ? (
            <p>Plans risk {formatUsd(risk)}. Not every open position has a limit.</p>
          ) : (
            <>
              <p>
                {atLeast ? 'At least ' : ''}
                {formatUsd(total)} at risk
                {equity === null ? '' : ` of ${formatUsd(equity)} equity`}.
              </p>
              {positions > 0 && typeof portfolio.positions_risk_usd === 'number' && (
                <p className="text-xs text-muted-foreground">
                  Plans {formatUsd(risk)}, open positions {atLeast}
                  {formatUsd(portfolio.positions_risk_usd)}. A taken plan with confirmed fills
                  counts through its position.
                </p>
              )}
            </>
          )}
          {notes && <p className="text-xs text-muted-foreground">{notes}</p>}
          <Link to="/settings/risk" className={`${link} self-start`}>
            Change the limit
          </Link>
        </div>
      </div>
    )
  }

  if (equity === null || share === null) {
    if (!hasPlans && positions === 0) return null
    const note = equityNote(figures, portfolio.equity_source)
    return (
      <p className="text-xs text-muted-foreground">
        {note ? note.text : 'Set your account equity to see the portfolio guard.'}{' '}
        <Link to={note?.href ?? '/settings/risk'} className={link}>
          {note?.link ?? 'Settings › Risk'}
        </Link>
      </p>
    )
  }

  const withPositions = positions > 0 || (portfolio.matched_risk_usd ?? 0) > 0
  const total = withPositions ? (portfolio.total_risk_usd ?? risk) : risk
  const totalShare = withPositions ? (portfolio.total_risk_pct ?? share) : share
  return (
    <p className="text-xs text-muted-foreground">
      {withPositions ? 'Open positions and plans risk' : 'Armed and taken plans risk'}{' '}
      <span className="price">
        {atLeast}
        {formatUsd(total)} ({atLeast}
        {formatShare(totalShare)} of equity; limit {percent(limit)})
      </span>
      .{notes && ` ${notes}`}
    </p>
  )
}
