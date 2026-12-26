import { useId } from 'react'
import { Link } from 'react-router'

import { Fact, FactGrid } from '@/components/Fact'
import { Hint } from '@/components/Hint'
import { Age } from '@/features/account/Age'
import {
  unreachable,
  useAccount,
  useChartPositions,
  useChartPositionsReadAt,
} from '@/features/account/queries'
import { isOld, positionOld } from '@/features/account/freshness'
import { useServerNow } from '@/features/account/useServerNow'
import { needsAnswer, useMatches } from '@/features/matches/queries'
import { formatQty, formatUsd } from '@/features/plans/format'
import { formatPrice } from '@/lib/format'
import type { Plan, PlanPosition as Position } from '@/lib/plans'
import { cn } from '@/lib/utils'

/** What the position can lose, in words; "plan" figures are left out when plans share it. */
function atRisk(p: Position, planned: string | null): string {
  if (p.risk_basis === 'unknown') return 'Not known'
  if (p.risk_usd === null) return 'No fixed limit'
  const usd = formatUsd(p.risk_usd)
  const plan = planned === null ? '' : ` (plan ${planned})`
  switch (p.risk_basis) {
    case 'stop':
      return `${usd} if the stop is hit${plan}`
    case 'liquidation':
      return `${usd} up to the liquidation price${plan}`
    case 'margin':
      // A lower bound: margin added by hand may be missing from it.
      return p.liq_price === null
        ? `At least ${usd}, its margin: Bybit gives no liquidation price${plan}`
        : `At least ${usd}, its margin${plan}`
    default:
      return 'No fixed limit'
  }
}

const list = (ids: readonly number[]) => {
  const names = ids.map((id) => `#${id}`)
  return names.length === 1
    ? `Plan ${names[0]} is on this position too.`
    : `Plans ${names.slice(0, -1).join(', ')} and ${names.at(-1)} are on this position too.`
}

/** The open position of a taken plan, beside the plan's own figures. */
export function PlanPosition({ plan, decimals }: { plan: Plan; decimals: number }) {
  const id = useId()
  const at = useServerNow()
  const margin = useAccount().data?.connection?.margin_mode
  const p = plan.position
  if (plan.status !== 'taken' || p === undefined) return null
  if (p === null) return <NoPosition plan={plan} />

  const price = (n: number) => formatPrice(n, decimals)
  const shared = p.shared_with ?? []
  const own = shared.length === 0
  const old = positionOld(p.read_at, at, p.old)
  const cross = margin === 'cross' || margin === 'portfolio'
  const planned = (text: string) => `planned ${text}`
  // Old figures are never shown as current: nothing of them is coloured.
  const tone = old ? undefined : ('invalidation' as const)
  return (
    <section
      aria-labelledby={id}
      className={cn('flex flex-col gap-2 rounded-lg border p-3', old && 'text-muted-foreground')}
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <h4 id={id} className="text-sm font-medium">
          Your position at Bybit
        </h4>
        <Age iso={p.read_at} now={at} stale={old} />
      </header>
      <FactGrid className="sm:grid-cols-2">
        <Fact
          term="your-entry"
          value={price(p.entry_price)}
          note={planned(price(plan.entry.price.perp))}
        />
        <Fact
          term="your-size"
          value={formatQty(p.qty, plan.instrument)}
          note={own ? planned(formatQty(plan.sizing.qty, plan.instrument)) : undefined}
        />
        <Fact
          term="your-stop"
          tone={tone}
          value={p.stop === null ? 'No fixed stop' : price(p.stop)}
          note={
            p.stop === null
              ? planned(price(plan.stop.price.perp))
              : `for ${p.stop_covers_all ? 'the whole position' : 'part of it'}, ${planned(price(plan.stop.price.perp))}`
          }
        />
        <Fact
          term="your-liquidation"
          tone={tone}
          value={
            p.liq_price === null
              ? 'Not given by Bybit'
              : `${cross ? '≈ ' : ''}${price(p.liq_price)}`
          }
          note={p.liq_price !== null && cross ? 'an estimate' : undefined}
        />
      </FactGrid>
      <p className="text-sm">
        <Hint term="at-risk">At risk</Hint>:{' '}
        <span className="price">{atRisk(p, own ? formatUsd(plan.sizing.risk_usd) : null)}</span>
      </p>
      {!own && <p className="text-xs text-muted-foreground">{list(shared)}</p>}
      <Link to="/account" className="self-start text-xs underline underline-offset-3">
        Bybit account
      </Link>
    </section>
  )
}

/**
 * Says that nothing is open, only when that is certain: a connected account that is read now, no
 * trade waiting for an answer, and no open position on the market's side. A plan of an earlier
 * trade can have no position while a later plan's is open.
 */
function NoPosition({ plan }: { plan: Plan }) {
  const at = useServerNow()
  const connection = useAccount().data?.connection
  const list = useChartPositions()
  const readAt = useChartPositionsReadAt()
  const positions = list.data
  const matches = useMatches().data
  if (!plan.instrument.endsWith('@bybit-perp') || !connection || !positions || !matches) return null
  if (connection.last_sync_at === null || isOld(connection, at)) return null
  // Nor from an old list: an empty one carries no time, so its request must be answering.
  if (unreachable(list) || (readAt !== null && positionOld(readAt, at))) return null
  if (matches.matches.some((m) => m.plan_id === plan.id && needsAnswer(m))) return null
  if (positions.some((x) => x.instrument === plan.instrument && x.side === plan.side)) return null
  const symbol = plan.instrument.split('@')[0]
  return (
    <p className="text-sm text-muted-foreground">
      Bybit shows no open {plan.side} position in {symbol}. If this trade is over, log the exit
      below.
    </p>
  )
}
