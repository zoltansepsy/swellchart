import { formatShare, formatUsd } from '@/features/plans/format'
import { momentText, type BacktestReport, type BacktestSummary } from '@/lib/backtests'

export function Coverage({ report, run }: { report: BacktestReport; run: BacktestSummary }) {
  return (
    <details className="rounded-lg border bg-card p-3 text-sm">
      <summary className="cursor-pointer rounded-sm font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50">
        What the run covered
      </summary>
      <div className="mt-3 flex flex-col gap-3">
        <ul className="flex flex-col gap-2">
          {report.coverage.map((y) => (
            <li key={y.year}>
              <span className="price font-medium">{y.year}</span>: {y.months_with_data} of{' '}
              {y.months_in_range} months with data, {y.covered_days} days.
              {Object.entries(y.missing_minutes)
                .filter(([, minutes]) => minutes > 0)
                .map(([key, minutes]) => (
                  <span key={key}>
                    {' '}
                    {minutes.toLocaleString('en-US')} minutes missing for {key}.
                  </span>
                ))}
              {y.closes_without_basis > 0 &&
                ` ${y.closes_without_basis.toLocaleString('en-US')} of ${y.closes.toLocaleString('en-US')} candle closes had no recent price from both markets, so no plan could be made there.`}
            </li>
          ))}
        </ul>
        <p className="text-muted-foreground">
          Engine {report.engine_version}. Fees {formatShare(report.costs.fee_per_side ?? 0)} and
          slippage {formatShare(report.costs.slippage ?? 0)} a side. Equity{' '}
          {formatUsd(report.equity_usd)}.
          {run.finished_at && ` Finished ${momentText(run.finished_at)}.`}
        </p>
      </div>
    </details>
  )
}
