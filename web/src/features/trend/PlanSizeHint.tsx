import { useTrendFilter } from '@/features/trend/api'
import { isBitcoinKey, limitText } from '@/features/trend/text'
import type { Plan } from '@/lib/plans'

function Hint({ notional, equity }: { notional: number; equity: number }) {
  const { data, isError } = useTrendFilter()
  // "Now" is not said of an out-of-date answer, or of one a failed refresh left behind.
  if (!data?.state || data.stale || isError) return null
  return (
    <p className="price text-xs text-muted-foreground">
      Trend filter size limit now: {limitText(data.state.size_limit)} of equity
      {equity > 0 && ` (this plan: ${limitText(notional / equity)})`}
    </p>
  )
}

/** Today's size limit next to the suggested size of an open long Bitcoin plan. It changes nothing. */
export function PlanSizeHint({ plan }: { plan: Plan }) {
  const open = plan.status === 'proposed' || plan.status === 'armed'
  if (!open || plan.side !== 'long' || !isBitcoinKey(plan.analysis_instrument)) return null
  return <Hint notional={plan.sizing.notional_usd} equity={plan.sizing.equity_usd} />
}
