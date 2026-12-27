import { TrendingDown, TrendingUp } from 'lucide-react'

import { Hint } from '@/components/Hint'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { label, targetLabel, type TermKey } from '@/features/help/terms'
import { decimalsOf, expiryShort, formatShare, nearEdge, planTitle } from '@/features/plans/format'
import { lineView } from '@/features/plans/line'
import { PlanStatusBadge, SideBadge } from '@/features/plans/parts'
import { useNow } from '@/features/plans/useNow'
import { formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { SETUP_NAMES, type Plan } from '@/lib/plans'
import { cn } from '@/lib/utils'

const COLUMNS: { head: string; term?: TermKey; numeric?: true }[] = [
  { head: 'Plan' },
  { head: 'Status', term: 'plan-status' },
  { head: label('entry'), term: 'entry', numeric: true },
  { head: label('stop'), term: 'stop', numeric: true },
  { head: targetLabel(1), term: 'target', numeric: true },
  { head: label('reward-to-risk'), term: 'reward-to-risk', numeric: true },
  { head: label('planned-risk'), term: 'planned-risk', numeric: true },
  { head: label('expires'), term: 'expires' },
]

/** The drawer's compact table; the row's button selects the plan. */
export function PlanTable({
  plans,
  selectedId,
  onSelect,
  instruments,
}: {
  plans: readonly Plan[]
  selectedId: string | null
  onSelect: (plan: Plan) => void
  instruments: readonly Instrument[] | undefined
}) {
  const now = useNow()
  return (
    <Table>
      <TableCaption className="sr-only">Trade plans, {plans.length} shown</TableCaption>
      <TableHeader className="sticky top-0 z-10 bg-card">
        <TableRow>
          {COLUMNS.map(({ head, term, numeric }) => (
            <TableHead
              key={head}
              // The drawer is not on phones; in a window that narrow the ? would cut the heads.
              className={cn('h-8 max-sm:[&_[data-hint]]:hidden', numeric && 'text-right')}
            >
              {term ? <Hint term={term}>{head}</Hint> : head}
            </TableHead>
          ))}
        </TableRow>
      </TableHeader>
      <TableBody>
        {plans.map((plan) => {
          const decimals = decimalsOf(plan.instrument, instruments)
          const selected = selectedId === String(plan.id)
          const target = plan.targets[0]
          // The line only moves toward the stop: down for a long.
          const Moves = plan.side === 'long' ? TrendingDown : TrendingUp
          const numbers = [
            formatPrice(plan.entry.price.perp, decimals),
            formatPrice(plan.stop.price.perp, decimals),
            target ? formatPrice(nearEdge(target.zone, plan.side), decimals) : '—',
            `${plan.reward_to_risk.toFixed(2)} to 1`,
            formatShare(plan.sizing.risk_pct),
          ]
          return (
            <TableRow
              key={plan.id}
              data-state={selected ? 'selected' : undefined}
              className="relative"
            >
              <TableCell className="py-1.5">
                <button
                  type="button"
                  aria-label={planTitle(plan)}
                  aria-current={selected ? 'true' : undefined}
                  onClick={() => onSelect(plan)}
                  className="flex items-center gap-2 rounded-sm text-left outline-none after:absolute after:inset-0 focus-visible:after:ring-3 focus-visible:after:ring-ring/50 focus-visible:after:ring-inset"
                >
                  <SideBadge side={plan.side} />
                  <span>
                    {SETUP_NAMES[plan.setup_type]} · {plan.timeframe}
                  </span>
                </button>
              </TableCell>
              <TableCell className="py-1.5">
                <PlanStatusBadge status={plan.status} />
              </TableCell>
              {numbers.map((value, i) => (
                <TableCell key={i} className="price py-1.5 text-right">
                  {i === 0 && lineView(plan)?.moving ? (
                    <span className="inline-flex items-center justify-end gap-1">
                      <Moves aria-hidden className="size-3.5 text-muted-foreground" />
                      {value}
                      <span className="sr-only">, moves every bar</span>
                    </span>
                  ) : (
                    value
                  )}
                </TableCell>
              ))}
              <TableCell className="py-1.5">{expiryShort(plan, now)}</TableCell>
            </TableRow>
          )
        })}
      </TableBody>
    </Table>
  )
}
