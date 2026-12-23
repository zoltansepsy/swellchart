import type { QueryClient } from '@tanstack/react-query'
import { Outlet } from 'react-router'

import { ApplyDialog as Apply } from '@/features/backtests/calibration/ApplyDialog'
import { CalibrationScreen } from '@/features/backtests/calibration/CalibrationScreen'
import { UndoDialog as Undo } from '@/features/backtests/calibration/UndoDialog'
import { fixtureRun, seedBacktests } from '@/test/backtestFixtures'
import {
  fixtureDetailOf,
  fixtureFit,
  fixtureFitReport,
  fixtureHistory,
  inForce,
  noCalibration,
  notEnoughReport,
  seedCalibration,
  stale,
  tunedReport,
} from '@/test/calibrationFixtures'
import type { FitDetail } from '@/lib/calibration'
import { resetStores } from '@/test/fixtures'
import { Providers } from '@/test/Providers'
import preview from '../../../../.storybook/preview'

const fits = () => [
  fixtureFit(),
  fixtureFit({ id: 2, status: 'failed', tune: false, error: 'boom' }),
]

function Screen({ seed, path }: { seed: (client: QueryClient) => void; path: string }) {
  return (
    <Providers
      path={path}
      seed={(c) => {
        seedBacktests(c, { role: 'admin', run: fixtureRun() })
        seed(c)
      }}
      screens={[
        { path: 'backtests/calibration', element: <CalibrationScreen /> },
        { path: 'backtests/calibration/:fitId', element: <CalibrationScreen /> },
      ]}
    >
      <Outlet />
    </Providers>
  )
}

const Page = ({ seed }: { seed: (client: QueryClient) => void }) => (
  <Screen path="/backtests/calibration" seed={seed} />
)

const FitPage = ({ detail }: { detail: FitDetail }) => (
  <Screen
    path={`/backtests/calibration/${detail.id}`}
    seed={(c) => seedCalibration(c, { calibration: inForce(), detail })}
  />
)

const meta = preview.meta({
  title: 'Backtests/Calibration',
  component: CalibrationScreen,
  parameters: { layout: 'fullscreen' },
  beforeEach: resetStores,
})

export const NoneYet = meta.story({ render: () => <Page seed={(c) => seedCalibration(c)} /> })

export const InForce = meta.story({
  render: () => (
    <Page
      seed={(c) =>
        seedCalibration(c, { calibration: inForce(), history: fixtureHistory(), fits: fits() })
      }
    />
  ),
})

export const Stale = meta.story({
  render: () => (
    <Page
      seed={(c) =>
        seedCalibration(c, { calibration: stale(), history: fixtureHistory(), fits: fits() })
      }
    />
  ),
})

export const Fit = meta.story({
  render: () => <FitPage detail={fixtureDetailOf(fixtureFitReport(), { tune: false })} />,
})

export const FitTuned = meta.story({
  render: () => <FitPage detail={fixtureDetailOf(tunedReport())} />,
})

export const FitNotEnoughData = meta.story({
  render: () => <FitPage detail={fixtureDetailOf(notEnoughReport())} />,
})

const dialog = (weights: boolean) => () => (
  <Providers seed={(c) => seedBacktests(c, { role: 'admin' })}>
    <Apply
      fitId={3}
      report={tunedReport()}
      // 0: the seeded weights count as read since the dialog opened.
      choice={{ weights, seen: weights ? noCalibration : inForce(), openedAt: 0 }}
      onClose={() => {}}
    />
  </Providers>
)

export const ApplyDialog = meta.story({ render: dialog(false) })

export const ApplyWithWeights = meta.story({ render: dialog(true) })

export const UndoDialog = meta.story({
  render: () => (
    <Providers>
      <Undo history={fixtureHistory()} openedAt={0} onClose={() => {}} />
    </Providers>
  ),
})
