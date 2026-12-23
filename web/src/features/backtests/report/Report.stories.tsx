import { Outlet } from 'react-router'

import { BacktestScreen } from '@/features/backtests/BacktestScreen'
import { Report } from '@/features/backtests/report/Report'
import type { Backtest, CurveTrades } from '@/lib/backtests'
import {
  emptyCurve,
  fixtureRun,
  fullCurve,
  noPlansReport,
  oneYearCurve,
  oneYearReport,
  seedBacktests,
  TRIM_REASON,
  versionOneReport,
} from '@/test/backtestFixtures'
import { fixtureFit, seedCalibration } from '@/test/calibrationFixtures'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../../.storybook/preview'

/** The report where members see it: on its run's screen, which grows with it. */
function Screen({
  run,
  curve,
  role = 'trader',
}: {
  run: Backtest
  curve: CurveTrades
  role?: 'admin' | 'trader'
}) {
  return (
    <Providers
      path={`/backtests/${run.id}`}
      seed={(c) => {
        seedBacktests(c, { role, run, curve })
        seedCalibration(c, { fits: [fixtureFit()] })
      }}
      screens={[{ path: 'backtests/:id', element: <BacktestScreen /> }]}
    >
      <Outlet />
    </Providers>
  )
}

const oneYear = (report = oneYearReport()) =>
  fixtureRun({
    start: '2025-12-22',
    requested_start: '2018-01-01',
    trim_reason: TRIM_REASON,
    chunks_total: 1,
    chunks_done: 1,
    report,
  })

const meta = preview.meta({
  title: 'Backtests/Report',
  component: Report,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const Full = meta.story({
  render: () => <Screen role="admin" run={fixtureRun()} curve={fullCurve()} />,
})

export const OneYear = meta.story({
  render: () => <Screen role="admin" run={oneYear()} curve={oneYearCurve()} />,
})

export const NoPlans = meta.story({
  render: () => <Screen run={oneYear(noPlansReport())} curve={emptyCurve()} />,
})

export const VersionOne = meta.story({
  render: () => <Screen run={oneYear(versionOneReport())} curve={oneYearCurve()} />,
})
