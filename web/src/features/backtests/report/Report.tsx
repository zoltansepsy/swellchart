import { useMe } from '@/features/auth/me'
import { FitOnRun } from '@/features/backtests/calibration/FitOnRun'
import { CountStats } from '@/features/backtests/report/CountStats'
import { Coverage } from '@/features/backtests/report/Coverage'
import { KeyFigures } from '@/features/backtests/report/KeyFigures'
import { Outcome } from '@/features/backtests/report/Outcome'
import { PlanTables } from '@/features/backtests/report/PlanTables'
import { RCurve } from '@/features/backtests/report/RCurve'
import { SetupOutcomes } from '@/features/backtests/report/SetupOutcomes'
import { Warnings } from '@/features/backtests/report/Warnings'
import type { Backtest, BacktestReport } from '@/lib/backtests'

export function Report({ run, report }: { run: Backtest; report: BacktestReport }) {
  const isAdmin = useMe().data?.role === 'admin'
  return (
    <div className="flex flex-col gap-6">
      <Warnings report={report} />
      <KeyFigures report={report} />
      <RCurve runId={run.id} report={report} />
      <PlanTables plans={report.plans} />
      <SetupOutcomes setups={report.setups} />
      <Outcome report={report} />
      <CountStats scenarios={report.scenarios} />
      <Coverage report={report} run={run} />
      {isAdmin && <FitOnRun run={run} />}
    </div>
  )
}
