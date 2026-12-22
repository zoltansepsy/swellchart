import { TriangleAlert } from 'lucide-react'
import { Link } from 'react-router'

import { formatShare, formatUsd } from '@/features/plans/format'
import type { Portfolio } from '@/lib/plans'

const percent = (fraction: number) => `${Number((fraction * 100).toFixed(2))}%`

const link = 'underline underline-offset-4 hover:text-foreground'

/**
 * The portfolio guard (spec: Trade planner › Portfolio guard): armed and taken plans' risk against
 * the limit. Without equity it says why there is none; `hasPlans` false leaves that to the empty
 * state.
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
  const { equity_usd: equity, risk_usd: risk, risk_pct: share, limit, warning } = portfolio
  if (equity === null || share === null) {
    if (!hasPlans) return null
    return (
      <p className="text-xs text-muted-foreground">
        Set your account equity to see the portfolio guard.{' '}
        <Link to="/settings/risk" className={link}>
          Settings › Risk
        </Link>
      </p>
    )
  }
  if (!warning) {
    return (
      <p className="text-xs text-muted-foreground">
        Armed and taken plans risk{' '}
        <span className="price">
          {formatUsd(risk)} ({formatShare(share)} of equity; limit {percent(limit)})
        </span>
        .
      </p>
    )
  }
  if (compact) {
    return (
      <p role="status" className="flex items-center gap-1.5 text-xs">
        <TriangleAlert aria-hidden className="size-3.5 shrink-0 text-warning" />
        <span>
          <strong className="font-medium">Portfolio guard:</strong> {warning}
        </span>
      </p>
    )
  }
  return (
    <div
      role="status"
      className="flex gap-2 rounded-lg border border-warning/60 bg-warning/10 p-3 text-sm"
    >
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
      <div className="flex min-w-0 flex-col gap-1">
        <strong className="font-medium">Portfolio guard</strong>
        <p>{warning}</p>
        <p className="price">
          Armed and taken plans risk {formatUsd(risk)} ({formatShare(share)}) of {formatUsd(equity)}{' '}
          equity; your limit is {percent(limit)}.
        </p>
        <Link to="/settings/risk" className={`${link} self-start`}>
          Change the limit
        </Link>
      </div>
    </div>
  )
}
