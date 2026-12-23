import { formatShare, formatUsd } from '@/features/plans/format'
import {
  countText,
  durationText,
  FEW,
  rText,
  shareText,
  type BacktestReport,
} from '@/lib/backtests'

function Tile({ label, figure, basis }: { label: string; figure: string; basis: string }) {
  return (
    <div className="flex flex-col gap-0.5 rounded-lg border bg-card p-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="price text-lg break-words">{figure}</dd>
      <dd className="text-xs text-muted-foreground">{basis}</dd>
    </div>
  )
}

export function KeyFigures({ report }: { report: BacktestReport }) {
  const s = report.plans.all
  const closed = s.closed > 0
  const hours = (h: number | null) => (h === null ? '—' : durationText(h * 3600))
  const trades = countText(s.closed, 'closed trade')
  return (
    <section aria-labelledby="figures-heading" className="flex flex-col gap-2">
      <h2 id="figures-heading" className="text-base font-medium">
        Key figures
      </h2>
      <dl className="grid grid-cols-2 gap-2 @lg:grid-cols-3">
        <Tile
          label="Plans made"
          figure={s.plans.toLocaleString('en-US')}
          basis={`${s.plans_per_month.toFixed(1)} a month`}
        />
        <Tile
          label="Win rate"
          figure={shareText(s.win_rate)}
          basis={`n ${s.closed.toLocaleString('en-US')} closed trades${closed && s.closed < FEW ? ' (few)' : ''}`}
        />
        <Tile label="Expectancy" figure={rText(s.expectancy_r)} basis="per plan made" />
        <Tile label="Average per closed trade" figure={rText(s.avg_r)} basis={trades} />
        <Tile label="Total" figure={closed ? rText(s.total_r) : '—'} basis={trades} />
        <Tile
          label="Worst drop"
          figure={closed ? rText(-s.max_drawdown_r) : '—'}
          basis="of the running total"
        />
        <Tile
          label="Average win, loss"
          figure={`${rText(s.avg_win_r)} / ${rText(s.avg_loss_r)}`}
          basis={`${countText(s.wins, 'win')}, ${countText(s.losses, 'loss', 'losses')}`}
        />
        <Tile
          label="Time in trade"
          figure={hours(s.median_hours_in_trade)}
          basis={`median; average ${hours(s.avg_hours_in_trade)}`}
        />
        <Tile
          label="Result"
          figure={closed ? formatUsd(s.pnl_usd) : '—'}
          basis={`on ${formatUsd(report.equity_usd)}, not compounded`}
        />
      </dl>
      <p className="text-xs text-muted-foreground">
        Plans that are not in the win rate: {s.expired} expired, {s.missed} missed, {s.open} open,{' '}
        {s.unknown} unknown.
      </p>
      <p className="text-xs text-muted-foreground">
        The whole position leaves at the first target. Partial takes and moved stops are not
        simulated. Fees {formatShare(report.costs.fee_per_side ?? 0)} and slippage{' '}
        {formatShare(report.costs.slippage ?? 0)} a side and funding are included.
      </p>
    </section>
  )
}
