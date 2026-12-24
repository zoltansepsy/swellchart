import { ListChecks } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { Button } from '@/components/ui/button'
import { useAccount } from '@/features/account/queries'
import { equityNote } from '@/features/plans/equity'
import { filterDef, type PlanFilter } from '@/features/plans/filters'
import type { Portfolio } from '@/lib/plans'

export function PlansEmpty({
  filter,
  portfolio,
  onShowOpen,
  compact,
}: {
  filter: PlanFilter
  portfolio: Portfolio
  onShowOpen: () => void
  compact?: boolean
}) {
  const figures = useAccount().data?.figures
  // Only the Open view waits for equity: ended plans are history, listed with or without it.
  if (portfolio.equity_usd === null && (filter === 'open' || filter === 'all')) {
    const note = equityNote(figures, portfolio.equity_source)
    return (
      <EmptyState
        compact={compact}
        icon={ListChecks}
        title={note?.title ?? 'Add your account equity to get trade plans'}
        action={
          <Button asChild variant="outline" size="sm">
            <Link to={note?.href ?? '/settings/risk'}>{note?.link ?? 'Settings › Risk'}</Link>
          </Button>
        }
      >
        {note?.text ?? 'Plans are sized from your equity, and none are made without it.'}
      </EmptyState>
    )
  }
  if (filter === 'open') {
    return (
      <EmptyState
        compact={compact}
        icon={ListChecks}
        title="No trade plans yet"
        action={
          <Button asChild variant="outline" size="sm">
            <Link to="/settings/instruments">Followed instruments</Link>
          </Button>
        }
      >
        Plans appear when a wave count on the BTC spot series sets up a trade that passes your
        filters. Follow BTCUSDT on Binance spot or the Bybit perpetual to get them.
      </EmptyState>
    )
  }
  return (
    <EmptyState
      compact={compact}
      icon={ListChecks}
      title={
        filter === 'all' ? 'No plans yet' : `No ${filterDef(filter).label.toLowerCase()} plans`
      }
      action={
        <Button variant="outline" size="sm" onClick={onShowOpen}>
          Show open plans
        </Button>
      }
    />
  )
}
