import { ListChecks } from 'lucide-react'
import { Link } from 'react-router'

import { EmptyState } from '@/components/EmptyState'
import { Button } from '@/components/ui/button'
import { useAccount } from '@/features/account/queries'
import { equityNote } from '@/features/plans/equity'
import { filterDef, type PlanFilter } from '@/features/plans/filters'
import { useWhyNoPlans } from '@/features/plans/useWhyNoPlans'
import type { WhyNoPlans } from '@/features/plans/why'
import { clean } from '@/features/settings/form/units'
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
        {note?.text ??
          'Plans are sized from your equity, and are made only for members who follow BTCUSDT on Binance spot or the Bybit perpetual.'}
      </EmptyState>
    )
  }
  if (filter === 'open') return <NoOpenPlans compact={compact} />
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

/** A component of its own, so that only the Open view asks why. */
function NoOpenPlans({ compact }: { compact?: boolean }) {
  const why = useWhyNoPlans()
  if (why.kind === 'loading') {
    return <EmptyState compact={compact} icon={ListChecks} title="No trade plans yet" />
  }
  const { title, text, to, link } = emptyText(why)
  return (
    <EmptyState
      compact={compact}
      icon={ListChecks}
      title={title}
      action={
        <Button asChild variant="outline" size="sm">
          <Link to={to}>{link}</Link>
        </Button>
      }
    >
      {text}
    </EmptyState>
  )
}

const percent = (share: number) => `${clean(share * 100)}%`
const FILTERS = { to: '/settings/filters', link: 'Settings › Plan filters' }
const INSTRUMENTS = { to: '/settings/instruments', link: 'Followed instruments' }

function emptyText(why: Exclude<WhyNoPlans, { kind: 'loading' }>) {
  switch (why.kind) {
    case 'unknown':
      return {
        title: 'No trade plans yet',
        text: 'Plans appear when a wave count on the BTC spot series sets up a trade that passes your filters. Follow BTCUSDT on Binance spot or the Bybit perpetual to get them.',
        ...INSTRUMENTS,
      }
    case 'not_following':
      return {
        title: 'You don’t follow a market that gets trade plans',
        text: 'Plans are made for the Bybit BTCUSDT perpetual, from the wave counts on Binance spot. Follow either one to get them.',
        ...INSTRUMENTS,
      }
    case 'general':
      return {
        title: 'No trade plans yet',
        text: 'Plans appear when a wave count on the BTC spot series sets up a trade that passes your filters.',
        ...FILTERS,
      }
    case 'likelihood': {
      // Rounded down, so it never reads as equal to the minimum.
      const best = Math.floor(why.best * 1000 + 1e-9) / 10
      return {
        title: 'Your minimum likelihood is above every current count',
        text: `You ask for at least ${percent(why.minimum)}. The highest current count has ${best}%. Up to ${why.stored} counts on a timeframe share 100%, so few have more than 15%.`,
        ...FILTERS,
      }
    }
    case 'waiting': {
      const likelihood = `at least ${percent(why.minimum)} relative likelihood`
      const reward = `a first target at least ${why.rewardToRisk}× as far as the stop after costs`
      const filters =
        why.opposing === null
          ? `${likelihood} and ${reward}`
          : `${likelihood}, ${reward}, and no more than ${percent(why.opposing)} of the next higher timeframe’s likelihood pointing the other way`
      return {
        title: 'No trade plans yet',
        text: `A plan appears when a BTC wave count offers a trade that passes your filters: ${filters}. Few do, so weeks can pass without a plan.`,
        ...FILTERS,
      }
    }
  }
}
