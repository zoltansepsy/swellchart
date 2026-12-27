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
        title={note?.title ?? 'How much money is in your trading account?'}
        action={
          <Button asChild variant="outline" size="sm">
            <Link to={note?.href ?? '/settings/risk'}>{note?.link ?? 'Enter it in Settings'}</Link>
          </Button>
        }
      >
        {note?.text ??
          'The app sizes each plan so that a stop costs only what you allow. It needs your account size for that. Plans are made only for members who follow BTCUSDT on Binance spot or the Bybit perpetual.'}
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
    return <EmptyState compact={compact} icon={ListChecks} title={NONE} />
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

const NONE = 'No trade plans right now'
const percent = (share: number) => `${clean(share * 100)}%`
const FILTERS = { to: '/settings/filters', link: 'See your filters' }
const INSTRUMENTS = { to: '/settings/instruments', link: 'Followed instruments' }

function emptyText(why: Exclude<WhyNoPlans, { kind: 'loading' }>) {
  switch (why.kind) {
    case 'unknown':
      return {
        title: NONE,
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
        title: NONE,
        text: 'A plan appears when a count offers a trade that passes your filters. Few do, so weeks can pass. Doing nothing is a normal result.',
        ...FILTERS,
      }
    case 'likelihood': {
      // Rounded down, so it never reads as equal to the minimum.
      const best = Math.floor(why.best * 1000 + 1e-9) / 10
      return {
        title: 'Your filter lets nothing through',
        text: `You ask for a share of the ranking of at least ${percent(why.minimum)}. The highest current count has ${best}%. Up to ${why.stored} counts of one candle length share 100%, so few have more than 15%.`,
        ...FILTERS,
        link: 'Change the filter',
      }
    }
    case 'waiting': {
      const likelihood = `a share of the ranking of at least ${percent(why.minimum)}`
      const reward = `a first target at least ${why.rewardToRisk}× as far as the stop after costs`
      const filters =
        why.opposing === null
          ? `${likelihood} and ${reward}`
          : `${likelihood}, ${reward}, and no more than ${percent(why.opposing)} of the next longer candles’ ranking pointing the other way`
      return {
        title: NONE,
        text: `A plan appears when a BTC wave count offers a trade that passes your filters: ${filters}. Few do, so weeks can pass without a plan. Doing nothing is a normal result.`,
        ...FILTERS,
      }
    }
  }
}
