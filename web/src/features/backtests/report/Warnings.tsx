import { TriangleAlert } from 'lucide-react'

import { countText, dayText, FEW, type BacktestReport } from '@/lib/backtests'

/** What to know before reading a figure; the API's own warnings word for word. */
function reportWarnings(report: BacktestReport): string[] {
  const { all, proxy } = report.plans
  const own: string[] = []
  if (all.plans === 0) {
    own.push(
      'No plans were made in this run. Your plan filters at the time decide which counts become plans (Settings, Plan filters).',
    )
  } else if (all.closed === 0) {
    own.push('No trade was closed, so there are no rates.')
  } else if (all.closed < FEW) {
    own.push(
      `Only ${countText(all.closed, 'closed trade')}. Rates from so few can easily be chance.`,
    )
  }
  if (report.proxy_until && proxy.plans > 0) {
    own.push(
      `${countText(proxy.plans, 'plan')} ${proxy.plans === 1 ? 'was' : 'were'} made before the perpetual's price history begins (${dayText(report.proxy_until)}). The spot price stood in for it there.`,
    )
  }
  return [...own, ...report.warnings]
}

export function Warnings({ report }: { report: BacktestReport }) {
  const warnings = reportWarnings(report)
  if (!warnings.length) return null
  return (
    <section aria-labelledby="first-heading" className="flex flex-col gap-2">
      <h2 id="first-heading" className="text-base font-medium">
        Read this first
      </h2>
      <ul className="flex flex-col gap-2 rounded-lg border bg-card p-3">
        {warnings.map((w) => (
          <li key={w} className="flex gap-2 text-sm">
            <TriangleAlert className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
            <span className="min-w-0 break-words">{w}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}
