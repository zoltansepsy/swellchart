import { render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { CandlesState } from '@/features/chart/useCandles'
import { ChartCellView } from '@/features/mtf/ChartCell'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { instruments, resetStores } from '@/test/fixtures'
import { fixturePlan, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'

// The cell's real overlays, without a chart: what needs one is left out, and whatever would draw a
// plan says so.
vi.mock('@/features/chart/ChartView', () => ({
  ChartView: ({ overlays }: { overlays?: React.ReactNode }) => (
    <div role="group" aria-label="cell chart">
      {overlays}
    </div>
  ),
}))
vi.mock('@/features/scenarios/chart/ScenarioLayer', () => ({ ScenarioLayer: () => null }))
vi.mock('@/features/mtf/CrosshairSyncLink', () => ({ CrosshairSyncLink: () => null }))
vi.mock('@/features/chart/bar/Reading', async (actual) => ({
  ...(await actual<typeof import('@/features/chart/bar/Reading')>()),
  CellReading: () => null,
}))
vi.mock('@/features/mtf/replay/ReplayFollow', () => ({ ReplayFollow: () => null }))
vi.mock('@/features/mtf/CellSummaryLine', () => ({ CellSummaryLine: () => null }))
vi.mock('@/features/plans/chart/PlanOverlay', () => ({
  PlanOverlay: () => <div role="group" aria-label="plan drawing" />,
}))

const perp = instruments.find((i) => i.key === 'BTCUSDT@bybit-perp')!

beforeEach(() => {
  resetStores()
  useUi.setState({ selection: { kind: 'plan', id: '101' } })
})

describe('ChartCellView', () => {
  it.each([
    ['grid', null],
    ['replay', { time: 1_700_000_000, stepTf: '1h' as const }],
  ])('draws no selected plan in the %s', (_, replay) => {
    render(
      <Providers seed={(c) => seedPlanQueries(c, { plans: [fixturePlan()] })}>
        <ChartCellView
          instrument={perp}
          tf="1h"
          candles={{ status: 'pending' } as CandlesState}
          live={{ store: createLiveTailStore(), status: 'unavailable' }}
          panes={{ volume: true, rsi: false, macd: false }}
          main
          counts={null}
          analysed={false}
          syncId={null}
          replay={replay}
        />
      </Providers>,
    )
    expect(screen.getByRole('group', { name: 'cell chart' })).toBeInTheDocument()
    expect(screen.queryByRole('group', { name: 'plan drawing' })).toBeNull()
  })
})
