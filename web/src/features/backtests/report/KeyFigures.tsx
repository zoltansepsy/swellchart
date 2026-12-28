import { Fact, FactGrid } from '@/components/Fact'
import { Fold } from '@/components/Fold'
import { TIMES_RISK } from '@/features/backtests/words'
import { formatShare, formatUsd } from '@/features/plans/format'
import {
  countText,
  durationText,
  FEW,
  rText,
  shareText,
  type BacktestReport,
} from '@/lib/backtests'

export function KeyFigures({ report }: { report: BacktestReport }) {
  const s = report.plans.all
  const closed = s.closed > 0
  const hours = (h: number | null) => (h === null ? '—' : durationText(h * 3600))
  const trades = countText(s.closed, 'closed trade')
  const total = closed ? rText(s.total_r) : '—'
  return (
    <section aria-labelledby="figures-heading" className="flex flex-col gap-2">
      <h2 id="figures-heading" className="text-base font-medium">
        Key figures
      </h2>
      <p className="text-sm text-muted-foreground">
        What these rules would have done in the past. It does not say what comes next. “{TIMES_RISK}
        ” means times what a trade risked.
      </p>
      <FactGrid>
        <Fact
          term="plan"
          label="Plans made"
          value={s.plans.toLocaleString('en-US')}
          note={`${s.plans_per_month.toFixed(1)} a month`}
        />
        <Fact
          term="won"
          value={shareText(s.win_rate)}
          note={`of ${trades}${closed && s.closed < FEW ? ' (few)' : ''}`}
        />
        <Fact term="average-result" value={rText(s.avg_r)} note={`${TIMES_RISK}, ${trades}`} />
        <Fact
          term="worst-drop"
          value={closed ? rText(-s.max_drawdown_r) : '—'}
          note={`${TIMES_RISK}, of the running total`}
        />
      </FactGrid>
      <Fold
        id="backtest-figures"
        title="All figures"
        summary={`total ${total} ${TIMES_RISK}`}
        pro="open"
      >
        <FactGrid>
          <Fact
            term="result-per-plan"
            value={rText(s.expectancy_r)}
            note={`${TIMES_RISK}, per plan made`}
          />
          <Fact term="r" label="Total result" value={total} note={`${TIMES_RISK}, ${trades}`} />
          <Fact
            term="r"
            label="Average win"
            value={rText(s.avg_win_r)}
            note={`${TIMES_RISK}, ${s.wins.toLocaleString('en-US')} reached target 1`}
          />
          <Fact
            term="r"
            label="Average loss"
            value={rText(s.avg_loss_r)}
            note={`${TIMES_RISK}, ${s.losses.toLocaleString('en-US')} hit the stop`}
          />
          <Fact
            term="time-in-trade"
            value={hours(s.median_hours_in_trade)}
            note={`median; average ${hours(s.avg_hours_in_trade)}`}
          />
          <Fact
            term="money-result"
            value={closed ? formatUsd(s.pnl_usd) : '—'}
            note={`on ${formatUsd(report.equity_usd)}, not compounded`}
          />
        </FactGrid>
      </Fold>
      <p className="text-xs text-muted-foreground">
        Plans that are not in the share won: {s.expired} expired, {s.missed} missed, {s.open} open,{' '}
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
